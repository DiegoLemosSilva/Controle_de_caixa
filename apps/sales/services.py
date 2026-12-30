"""
Regras de negócio das comandas.

- A baixa do estoque ocorre quando o item é lançado na comanda aberta.
- Remover item ou cancelar a comanda gera movimento de estorno.
- Não se vende o que não está em estoque: sem saldo suficiente, o lançamento é recusado.
- Fechar a comanda cria uma Receita por pagamento (`create_revenue`), então
  maquininha, taxa e arredondamento seguem as regras já existentes.
- Fiado NÃO faz parte da comanda (continua apenas como controle).
"""

from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.businesses.models import Business
from apps.inventory.services import (
    register_sale_output,
    register_sale_reversal,
    to_quantity,
    validate_quantity_for_product,
)
from apps.revenues.models import Revenue
from apps.revenues.services import cancel_revenue, create_revenue

from .models import Tab, TabItem, TabPayment

CENT = Decimal('0.01')


def _to_money(value):
    try:
        amount = Decimal(value)
    except Exception:
        raise ValidationError('Informe um valor válido.')
    if not amount.is_finite():
        raise ValidationError('Informe um valor válido.')
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def _locked_tab(business, tab):
    """Trava a comanda garantindo que pertence à empresa informada."""
    try:
        return Tab.objects.select_for_update().get(pk=tab.pk, business=business)
    except Tab.DoesNotExist:
        raise ValidationError('Comanda inválida.')


def _tab_description(tab):
    name = tab.display_name
    return f'Comanda #{tab.number}' + (f' - {name}' if name else '')


@transaction.atomic
def open_tab(business, user, customer, label=''):
    """
    Abre uma comanda com o próximo número da empresa.

    Só clientes cadastrados (ativos e da mesma empresa) podem ter comanda.
    """
    if customer is None or customer.business_id != business.pk:
        raise ValidationError('Selecione um cliente cadastrado para abrir a comanda.')
    if not customer.is_active:
        raise ValidationError('O cliente está inativo.')
    Business.objects.select_for_update().get(pk=business.pk)
    last = Tab.objects.filter(business=business).aggregate(last=Max('number'))['last'] or 0
    return Tab.objects.create(
        business=business,
        number=last + 1,
        customer=customer,
        label=(label or '').strip()[:100],
        opened_by=user,
    )


@transaction.atomic
def add_item(business, user, tab, product, quantity):
    """
    Lança um item na comanda aberta e baixa o estoque na hora.

    Recusa o lançamento quando o estoque não cobre a quantidade.
    """
    tab = _locked_tab(business, tab)
    if not tab.is_open:
        raise ValidationError('Só é possível lançar itens em comandas abertas.')
    if product.business_id != business.pk:
        raise ValidationError('Produto inválido.')
    if not product.is_active:
        raise ValidationError('O produto está inativo.')
    quantity = to_quantity(quantity)
    if quantity <= 0:
        raise ValidationError('A quantidade deve ser maior que zero.')
    validate_quantity_for_product(product, quantity)
    subtotal = (quantity * product.sale_price).quantize(CENT, rounding=ROUND_HALF_UP)
    if subtotal <= 0:
        raise ValidationError('O valor do item deve ser maior que zero.')
    movement = register_sale_output(
        business, user, product, quantity, _tab_description(tab),
    )
    item = TabItem.objects.create(
        tab=tab,
        product=product,
        product_name=product.name,
        unit=product.unit,
        unit_price=product.sale_price,
        unit_cost=product.cost_price,
        unit_volume=product.bulk_volume,
        quantity=quantity,
        added_by=user,
        movement=movement,
    )
    return item


@transaction.atomic
def remove_item(business, user, item):
    """Remove um item da comanda aberta e estorna o estoque (histórico preservado)."""
    try:
        item = TabItem.objects.select_for_update().select_related('tab').get(
            pk=item.pk, tab__business=business
        )
    except TabItem.DoesNotExist:
        raise ValidationError('Item inválido.')
    tab = _locked_tab(business, item.tab)
    if not tab.is_open:
        raise ValidationError('Só é possível remover itens de comandas abertas.')
    if item.is_removed:
        raise ValidationError('Este item já foi removido.')
    reversal = register_sale_reversal(
        business, user, item.product, item.quantity,
        f'Item removido da {_tab_description(tab)}',
    )
    item.removed_at = timezone.now()
    item.removed_by = user
    item.reversal_movement = reversal
    item.save(update_fields=['removed_at', 'removed_by', 'reversal_movement', 'updated_at'])
    return item


@transaction.atomic
def close_tab(business, user, tab, payments):
    """
    Fecha a comanda. `payments` é uma lista de dicts com
    `method`, `amount` e `machine` (opcional). A soma deve ser igual ao
    total da comanda. Cada pagamento gera uma Receita.
    """
    Business.objects.select_for_update().get(pk=business.pk)
    tab = _locked_tab(business, tab)
    if not tab.is_open:
        raise ValidationError('Só é possível fechar comandas abertas.')
    total = tab.total
    if total <= 0:
        raise ValidationError('A comanda não tem itens para fechar.')
    if not payments:
        raise ValidationError('Informe ao menos uma forma de pagamento.')

    normalized = []
    for payment in payments:
        amount = _to_money(payment.get('amount'))
        if amount <= 0:
            raise ValidationError('O valor de cada pagamento deve ser maior que zero.')
        normalized.append((payment.get('method'), payment.get('machine'), amount))
    paid = sum((amount for _, _, amount in normalized), Decimal('0.00'))
    if paid != total:
        raise ValidationError(
            f'A soma dos pagamentos (R$ {paid}) deve ser igual ao total da comanda (R$ {total}).'
        )

    today = timezone.localdate()
    for method, machine, amount in normalized:
        revenue = create_revenue(
            business, user, today, method, amount,
            machine=machine, description=_tab_description(tab),
        )
        TabPayment.objects.create(
            tab=tab, method=method, machine=machine, amount=amount, revenue=revenue,
        )
    tab.status = Tab.STATUS_CLOSED
    tab.closed_at = timezone.now()
    tab.closed_by = user
    tab.save(update_fields=['status', 'closed_at', 'closed_by', 'updated_at'])
    return tab


@transaction.atomic
def cancel_tab(business, user, tab):
    """
    Cancela a comanda (aberta ou fechada). Cancela as Receitas geradas
    e estorna o estoque dos itens ativos. O histórico é preservado.
    """
    Business.objects.select_for_update().get(pk=business.pk)
    tab = _locked_tab(business, tab)
    if tab.is_cancelled:
        raise ValidationError('Esta comanda já foi cancelada.')
    if tab.is_closed:
        for payment in tab.payments.select_related('revenue'):
            if payment.revenue.status == Revenue.STATUS_ACTIVE:
                cancel_revenue(payment.revenue, user, from_tab=True)
    for item in tab.active_items().select_related('product'):
        reversal = register_sale_reversal(
            business, user, item.product, item.quantity,
            f'Cancelamento da {_tab_description(tab)}',
        )
        item.removed_at = timezone.now()
        item.removed_by = user
        item.reversal_movement = reversal
        item.save(update_fields=['removed_at', 'removed_by', 'reversal_movement', 'updated_at'])
    tab.status = Tab.STATUS_CANCELLED
    tab.cancelled_at = timezone.now()
    tab.cancelled_by = user
    tab.save(update_fields=['status', 'cancelled_at', 'cancelled_by', 'updated_at'])
    return tab
