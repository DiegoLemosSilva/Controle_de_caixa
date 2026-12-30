"""
Regras de negócio do estoque.

O saldo de um produto é sempre a soma dos movimentos (StockMovement).
Movimentos nunca são editados nem apagados. Não se vende o que não está em
estoque: a saída por venda é recusada quando o saldo não cobre a quantidade.
"""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.businesses.models import Business

from .models import BulkMovement, BulkStock, Bottling, Product, StockMovement

ZERO = Decimal('0.000')
QUANTITY_STEP = Decimal('0.001')
MAX_QUANTITY = Decimal('999999999.999')


def to_quantity(value):
    """Converte para Decimal com 3 casas (meio para cima), validando limites."""
    try:
        quantity = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError('Informe uma quantidade válida.')
    if not quantity.is_finite():
        raise ValidationError('Informe uma quantidade válida.')
    quantity = quantity.quantize(QUANTITY_STEP, rounding=ROUND_HALF_UP)
    if abs(quantity) > MAX_QUANTITY:
        raise ValidationError('A quantidade excede o limite permitido.')
    return quantity


def validate_quantity_for_product(product, quantity):
    """Produtos vendidos por unidade só aceitam quantidades inteiras."""
    if not product.allows_fraction and quantity != quantity.to_integral_value():
        raise ValidationError(
            f'O produto "{product.name}" é vendido por unidade: use quantidade inteira.'
        )


def _locked_product(business, product):
    """Trava o produto garantindo que pertence à empresa informada."""
    try:
        locked = Product.objects.select_for_update().get(pk=product.pk, business=business)
    except Product.DoesNotExist:
        raise ValidationError('Produto inválido.')
    return locked


def stock_of(product):
    total = StockMovement.objects.filter(product=product).aggregate(
        total=Sum('quantity')
    )['total']
    return total or ZERO


def stock_balances(business):
    """Retorna {product_id: saldo} apenas para produtos com movimentos."""
    rows = (
        StockMovement.objects.filter(business=business)
        .values('product_id')
        .annotate(total=Sum('quantity'))
    )
    return {row['product_id']: row['total'] for row in rows}


@transaction.atomic
def record_movement(business, user, product, kind, quantity, reason='', unit_cost=None):
    """
    Registra um movimento de estoque.

    `quantity` é sempre informada como valor do movimento COM SINAL já
    resolvido pelo chamador, exceto para os atalhos abaixo. Aqui só se
    valida: empresa, quantidade diferente de zero e unidade do produto.
    """
    product = _locked_product(business, product)
    quantity = to_quantity(quantity)
    if quantity == 0:
        raise ValidationError('A quantidade não pode ser zero.')
    validate_quantity_for_product(product, quantity)
    if kind not in dict(StockMovement.KIND_CHOICES):
        raise ValidationError('Tipo de movimento inválido.')
    if unit_cost is not None and Decimal(unit_cost) < 0:
        raise ValidationError('O custo não pode ser negativo.')
    return StockMovement.objects.create(
        business=business,
        product=product,
        kind=kind,
        quantity=quantity,
        unit_cost=unit_cost,
        reason=(reason or '').strip(),
        created_by=user,
    )


def register_entry(business, user, product, quantity, reason='', unit_cost=None):
    """Entrada de estoque (compra, estoque inicial). A quantidade deve ser positiva."""
    quantity = to_quantity(quantity)
    if quantity <= 0:
        raise ValidationError('A quantidade da entrada deve ser maior que zero.')
    return record_movement(
        business, user, product, StockMovement.KIND_ENTRY, quantity,
        reason or 'Entrada de estoque', unit_cost,
    )


def register_loss(business, user, product, quantity, reason=''):
    """Perda (quebra, vencimento). A quantidade informada é positiva; o movimento é negativo."""
    quantity = to_quantity(quantity)
    if quantity <= 0:
        raise ValidationError('A quantidade da perda deve ser maior que zero.')
    return record_movement(
        business, user, product, StockMovement.KIND_LOSS, -quantity,
        reason or 'Perda de estoque',
    )


def register_adjustment(business, user, product, quantity, reason=''):
    """Ajuste com sinal (positivo soma, negativo subtrai). Exige motivo."""
    if not (reason or '').strip():
        raise ValidationError('Informe o motivo do ajuste.')
    return record_movement(
        business, user, product, StockMovement.KIND_ADJUSTMENT, quantity, reason,
    )


@transaction.atomic
def undo_stock_movement(business, user, movement):
    """
    Desfaz uma entrada, perda ou ajuste manual com um movimento de estorno
    (sinal oposto) ligado ao original. Nada é apagado nem editado, e cada
    movimento só pode ser desfeito uma vez.
    """
    try:
        original = StockMovement.objects.select_for_update().get(
            pk=movement.pk, business=business,
        )
    except StockMovement.DoesNotExist:
        raise ValidationError('Movimento inválido.')
    if original.kind not in StockMovement.UNDOABLE_KINDS:
        raise ValidationError(
            'Só entradas, perdas e ajustes manuais podem ser desfeitos aqui. '
            'Vendas e engarrafamentos são desfeitos pela comanda ou pelo engarrafamento.'
        )
    if StockMovement.objects.filter(reverses=original).exists():
        raise ValidationError('Este movimento já foi desfeito.')
    product = _locked_product(business, original.product)
    return StockMovement.objects.create(
        business=business,
        product=product,
        kind=StockMovement.KIND_UNDO,
        quantity=-original.quantity,
        reverses=original,
        reason=f'Desfez {original.get_kind_display().lower()} #{original.pk}',
        created_by=user,
    )


@transaction.atomic
def register_sale_output(business, user, product, quantity, reason=''):
    """
    Saída por venda (usada pelas comandas). Recusa a venda quando o estoque
    não cobre a quantidade. O produto fica travado durante a conferência,
    para duas vendas simultâneas não passarem juntas.
    """
    quantity = to_quantity(quantity)
    if quantity <= 0:
        raise ValidationError('A quantidade vendida deve ser maior que zero.')
    locked = _locked_product(business, product)
    available = stock_of(locked)
    if available < quantity:
        disponivel = f'{available.normalize():f}' if available > 0 else '0'
        raise ValidationError(
            f'Estoque insuficiente de "{locked.name}": disponível {disponivel}.'
        )
    return record_movement(
        business, user, locked, StockMovement.KIND_SALE, -quantity, reason,
    )


def register_sale_reversal(business, user, product, quantity, reason=''):
    """Estorno de uma saída por venda (devolve a quantidade ao estoque)."""
    quantity = to_quantity(quantity)
    if quantity <= 0:
        raise ValidationError('A quantidade do estorno deve ser maior que zero.')
    return record_movement(
        business, user, product, StockMovement.KIND_REVERSAL, quantity, reason,
    )


# --- Tanque (estoque a granel, em litros) ---------------------------------

VOLUME_UNIT_L = 'l'
VOLUME_UNIT_ML = 'ml'
VOLUME_UNIT_CHOICES = [(VOLUME_UNIT_ML, 'mL'), (VOLUME_UNIT_L, 'L')]


def to_liters(value, unit):
    """Converte um volume em mL ou L para litros (3 casas), rejeitando valores <= 0."""
    if unit not in (VOLUME_UNIT_L, VOLUME_UNIT_ML):
        raise ValidationError('Unidade de volume inválida.')
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError('Informe um volume válido.')
    if not amount.is_finite() or amount <= 0:
        raise ValidationError('O volume deve ser maior que zero.')
    if unit == VOLUME_UNIT_ML:
        amount = amount / Decimal('1000')
    liters = amount.quantize(QUANTITY_STEP, rounding=ROUND_HALF_UP)
    if liters <= 0:
        raise ValidationError('O volume deve ser de pelo menos 1 mL.')
    if liters > MAX_QUANTITY:
        raise ValidationError('O volume excede o limite permitido.')
    return liters


def bulk_balance(bulk):
    total = BulkMovement.objects.filter(bulk_stock=bulk).aggregate(
        total=Sum('quantity')
    )['total']
    return total or ZERO


def bulk_balances(business):
    """Retorna {tanque_id: litros} apenas para tanques com movimentos."""
    rows = (
        BulkMovement.objects.filter(business=business)
        .values('bulk_stock_id')
        .annotate(total=Sum('quantity'))
    )
    return {row['bulk_stock_id']: row['total'] for row in rows}


def _locked_bulk(business, bulk):
    try:
        return BulkStock.objects.select_for_update().get(pk=bulk.pk, business=business)
    except BulkStock.DoesNotExist:
        raise ValidationError('Tanque inválido.')


def _optional_money(value, label):
    """Converte valor monetário opcional (None/'' => None); rejeita negativos."""
    if value is None or value == '':
        return None
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f'Informe um valor válido para {label}.')
    if not amount.is_finite() or amount < 0:
        raise ValidationError(f'O valor de {label} não pode ser negativo.')
    amount = amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    if amount > Decimal('9999999999.99'):
        raise ValidationError(f'O valor de {label} excede o limite permitido.')
    return amount


@transaction.atomic
def record_bulk_movement(business, user, bulk, kind, liters, reason='',
                         purchase_amount=None, freight_amount=None):
    """
    Registra um movimento do tanque (litros com sinal). Saídas que deixariam
    o saldo negativo são bloqueadas: o tanque nunca fica negativo.
    """
    bulk = _locked_bulk(business, bulk)
    if kind not in dict(BulkMovement.KIND_CHOICES):
        raise ValidationError('Tipo de movimento inválido.')
    liters = to_quantity(liters)
    if liters == 0:
        raise ValidationError('A quantidade não pode ser zero.')
    if liters < 0 and bulk_balance(bulk) + liters < 0:
        raise ValidationError(
            f'Litros insuficientes no tanque "{bulk.name}": '
            f'saldo de {bulk_balance(bulk)} L.'
        )
    purchase_amount = _optional_money(purchase_amount, 'compra')
    freight_amount = _optional_money(freight_amount, 'frete')
    if kind != BulkMovement.KIND_ENTRY and (
            purchase_amount is not None or freight_amount is not None):
        raise ValidationError('Compra e frete só podem ser informados em entradas.')
    return BulkMovement.objects.create(
        business=business, bulk_stock=bulk, kind=kind, quantity=liters,
        reason=(reason or '').strip(), created_by=user,
        purchase_amount=purchase_amount, freight_amount=freight_amount,
    )


def register_bulk_entry(business, user, bulk, liters, reason='',
                        purchase_amount=None, freight_amount=None):
    """Entrada no tanque, opcionalmente com o valor da compra e o frete."""
    liters = to_quantity(liters)
    if liters <= 0:
        raise ValidationError('Os litros da entrada devem ser maiores que zero.')
    return record_bulk_movement(
        business, user, bulk, BulkMovement.KIND_ENTRY, liters, reason or 'Entrada no tanque',
        purchase_amount=purchase_amount, freight_amount=freight_amount,
    )


DEFAULT_BULK_NAME = 'Pinga'


def get_or_create_pinga(business):
    """Retorna o tanque da Pinga da empresa, criando-o se ainda não existir."""
    bulk = BulkStock.objects.filter(
        business=business, name__iexact=DEFAULT_BULK_NAME,
    ).first()
    if bulk is None:
        bulk = BulkStock.objects.create(business=business, name=DEFAULT_BULK_NAME)
    return bulk


@transaction.atomic
def register_bulk_purchase(business, user, name, liters, reason='',
                           purchase_amount=None, freight_amount=None):
    """
    Entrada de mercadoria no estoque bruto, identificada pelo nome do líquido.
    Se o líquido ainda não existe na empresa, ele é criado automaticamente
    (não há cadastro prévio de tanque). Retorna o movimento de entrada.
    """
    name = ' '.join((name or '').split())
    if not name:
        raise ValidationError('Informe o nome do líquido.')
    if len(name) > 150:
        raise ValidationError('O nome do líquido é muito longo.')
    # Serializa por empresa para evitar duas criações simultâneas do mesmo líquido.
    Business.objects.select_for_update().get(pk=business.pk)
    bulk = BulkStock.objects.filter(business=business, name__iexact=name).first()
    if bulk is None:
        bulk = BulkStock.objects.create(business=business, name=name)
    elif not bulk.is_active:
        bulk.is_active = True
        bulk.save(update_fields=['is_active', 'updated_at'])
    return register_bulk_entry(
        business, user, bulk, liters, reason,
        purchase_amount=purchase_amount, freight_amount=freight_amount,
    )


def register_bulk_loss(business, user, bulk, liters, reason=''):
    liters = to_quantity(liters)
    if liters <= 0:
        raise ValidationError('Os litros da perda devem ser maiores que zero.')
    return record_bulk_movement(
        business, user, bulk, BulkMovement.KIND_LOSS, -liters, reason or 'Perda no tanque',
    )


def register_bulk_adjustment(business, user, bulk, liters, reason=''):
    if not (reason or '').strip():
        raise ValidationError('Informe o motivo do ajuste.')
    return record_bulk_movement(
        business, user, bulk, BulkMovement.KIND_ADJUSTMENT, liters, reason,
    )


@transaction.atomic
def bottle(business, user, product, units):
    """
    Engarrafa: abate `units x volume` litros do tanque do produto e soma
    `units` ao estoque de venda. Bloqueia se faltar líquido no tanque.
    """
    product = _locked_product(business, product)
    if not product.is_active:
        raise ValidationError('O produto está inativo.')
    if product.bulk_stock_id is None or product.bulk_volume is None:
        raise ValidationError('Este produto não está ligado a um tanque.')
    try:
        units_dec = Decimal(units)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError('Informe uma quantidade válida de unidades.')
    if (not units_dec.is_finite() or units_dec <= 0
            or units_dec != units_dec.to_integral_value()):
        raise ValidationError('Informe um número inteiro de unidades maior que zero.')
    units_int = int(units_dec)
    liters = (product.bulk_volume * units_int).quantize(QUANTITY_STEP, rounding=ROUND_HALF_UP)
    if liters > MAX_QUANTITY:
        raise ValidationError('A quantidade excede o limite permitido.')
    bulk = _locked_bulk(business, product.bulk_stock)
    bulk_move = record_bulk_movement(
        business, user, bulk, BulkMovement.KIND_BOTTLING, -liters,
        f'Engarrafamento: {units_int} x {product.name}',
    )
    stock_move = record_movement(
        business, user, product, StockMovement.KIND_BOTTLING, units_int,
        f'Engarrafamento de {liters} L do tanque {bulk.name}',
    )
    return Bottling.objects.create(
        business=business, product=product, bulk_stock=bulk, units=units_int,
        volume_per_unit=product.bulk_volume, liters=liters,
        bulk_movement=bulk_move, stock_movement=stock_move, created_by=user,
    )


def return_preview(business, product):
    """Quantas garrafas e litros voltariam ao tanque se o produto fosse inativado."""
    units = stock_of(product)
    if (units <= 0 or product.bulk_stock_id is None or product.bulk_volume is None):
        return ZERO, ZERO
    liters = (units * product.bulk_volume).quantize(QUANTITY_STEP, rounding=ROUND_HALF_UP)
    return units, liters


@transaction.atomic
def deactivate_product(business, user, product):
    """
    Inativa o produto. Se ainda houver garrafas em estoque, elas saem do
    estoque de venda e os litros correspondentes voltam ao tanque, por
    movimentos novos (nada é apagado). Retorna (unidades, litros) devolvidos.
    """
    product = _locked_product(business, product)
    if not product.is_active:
        raise ValidationError('O produto já está inativo.')
    units, liters = ZERO, ZERO
    if product.bulk_stock_id is not None and product.bulk_volume is not None:
        units, liters = return_preview(business, product)
        if units > 0:
            bulk = _locked_bulk(business, product.bulk_stock)
            record_movement(
                business, user, product, StockMovement.KIND_RETURN_TO_BULK, -units,
                f'Produto inativado: {liters} L devolvidos ao tanque {bulk.name}',
            )
            record_bulk_movement(
                business, user, bulk, BulkMovement.KIND_RETURN_FROM_PRODUCT, liters,
                f'Produto inativado: {units.normalize():f} x {product.name}',
            )
    product.is_active = False
    product.save(update_fields=['is_active', 'updated_at'])
    return units, liters


@transaction.atomic
def undo_bottling(business, user, bottling):
    """
    Desfaz o engarrafamento com estornos: litros voltam ao tanque e as
    unidades saem do estoque de venda. Só é possível se o estoque de venda
    ainda cobrir as unidades (ou seja, não foram vendidas).
    """
    try:
        bottling = Bottling.objects.select_for_update().get(
            pk=bottling.pk, business=business
        )
    except Bottling.DoesNotExist:
        raise ValidationError('Engarrafamento inválido.')
    if bottling.is_undone:
        raise ValidationError('Este engarrafamento já foi desfeito.')
    product = _locked_product(business, bottling.product)
    bulk = _locked_bulk(business, bottling.bulk_stock)
    if stock_of(product) < bottling.units:
        raise ValidationError(
            'Não é possível desfazer: parte das unidades já saiu do estoque de venda.'
        )
    undo_stock = record_movement(
        business, user, product, StockMovement.KIND_BOTTLING_UNDO, -bottling.units,
        f'Estorno de engarrafamento #{bottling.pk}',
    )
    undo_bulk = record_bulk_movement(
        business, user, bulk, BulkMovement.KIND_BOTTLING_UNDO, bottling.liters,
        f'Estorno de engarrafamento #{bottling.pk}',
    )
    bottling.undone_at = timezone.now()
    bottling.undone_by = user
    bottling.undo_bulk_movement = undo_bulk
    bottling.undo_stock_movement = undo_stock
    bottling.save(update_fields=[
        'undone_at', 'undone_by', 'undo_bulk_movement', 'undo_stock_movement', 'updated_at',
    ])
    return bottling
