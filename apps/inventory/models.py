"""
Modelos de produtos e estoque.

O estoque NUNCA é um número editável: é a soma dos movimentos
(StockMovement). Movimentos não são editados nem apagados; erros são
corrigidos com um novo movimento (ajuste ou estorno). Isso preserva o
histórico completo (AGENTS.md, seção 8).
"""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.businesses.models import Business
from apps.core.constants import MONEY_DECIMAL_PLACES, MONEY_MAX_DIGITS
from apps.core.models import TimestampedModel

MONEY_CENT = Decimal('0.01')
QUANTITY_MAX_DIGITS = 12
QUANTITY_DECIMAL_PLACES = 3


class Product(TimestampedModel):
    """Produto vendável de uma empresa. Todo produto controla estoque."""

    UNIT_UN = 'un'
    UNIT_KG = 'kg'
    UNIT_L = 'l'
    UNIT_CHOICES = [
        (UNIT_UN, 'Unidade'),
        (UNIT_KG, 'Quilo (kg)'),
        (UNIT_L, 'Litro (L)'),
    ]

    business = models.ForeignKey(
        Business,
        verbose_name='Empresa',
        on_delete=models.CASCADE,
        related_name='products',
    )
    name = models.CharField('Nome', max_length=150)
    code = models.CharField('Código', max_length=50, blank=True)
    unit = models.CharField('Unidade', max_length=5, choices=UNIT_CHOICES, default=UNIT_UN)
    sale_price = models.DecimalField(
        'Preço de venda', max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES,
    )
    cost_price = models.DecimalField(
        'Custo', max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES,
        null=True, blank=True,
    )
    bulk_stock = models.ForeignKey(
        'BulkStock', verbose_name='Tanque de origem', on_delete=models.PROTECT,
        related_name='products', null=True, blank=True,
    )
    bulk_volume = models.DecimalField(
        'Volume por unidade (litros)', max_digits=QUANTITY_MAX_DIGITS,
        decimal_places=QUANTITY_DECIMAL_PLACES, null=True, blank=True,
    )
    is_active = models.BooleanField('Ativo', default=True)

    class Meta:
        verbose_name = 'Produto'
        verbose_name_plural = 'Produtos'
        ordering = ['name']
        indexes = [
            models.Index(fields=['business', 'name']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['business', 'name'], name='unique_product_name_per_business'
            ),
            models.CheckConstraint(
                condition=models.Q(sale_price__gt=0), name='product_sale_price_positive'
            ),
            models.CheckConstraint(
                condition=models.Q(cost_price__isnull=True) | models.Q(cost_price__gte=0),
                name='product_cost_price_not_negative',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(bulk_stock__isnull=True, bulk_volume__isnull=True)
                    | models.Q(bulk_stock__isnull=False, bulk_volume__gt=0)
                ),
                name='product_bulk_link_consistent',
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def is_bottled(self):
        return self.bulk_stock_id is not None

    def clean(self):
        if (self.bulk_stock_id is None) != (self.bulk_volume is None):
            raise ValidationError('Informe o tanque e o volume por unidade juntos.')
        if self.bulk_stock_id is not None:
            if self.bulk_volume <= 0:
                raise ValidationError('O volume por unidade deve ser maior que zero.')
            if self.unit != self.UNIT_UN:
                raise ValidationError('Produtos ligados a um tanque devem usar a unidade "un".')
        if self.sale_price is not None and self.sale_price <= 0:
            raise ValidationError('O preço de venda deve ser maior que zero.')
        if self.cost_price is not None and self.cost_price < 0:
            raise ValidationError('O custo não pode ser negativo.')

    @property
    def allows_fraction(self):
        return self.unit != self.UNIT_UN

    @property
    def volume_label(self):
        """Volume de 1 unidade para exibição: '500 mL' ou '2 L'."""
        if self.bulk_volume is None:
            return ''
        if self.bulk_volume < 1:
            return f'{(self.bulk_volume * 1000).normalize():f} mL'
        return f'{self.bulk_volume.normalize():f} L'

    @property
    def stock(self):
        """Saldo atual: soma dos movimentos do produto."""
        total = self.movements.aggregate(total=models.Sum('quantity'))['total']
        return total or 0


class StockMovement(TimestampedModel):
    """
    Movimento de estoque imutável. A quantidade é com sinal: positiva
    aumenta o estoque; negativa diminui.
    """

    KIND_ENTRY = 'entry'
    KIND_ADJUSTMENT = 'adjustment'
    KIND_LOSS = 'loss'
    KIND_SALE = 'sale'
    KIND_REVERSAL = 'reversal'
    KIND_BOTTLING = 'bottling'
    KIND_BOTTLING_UNDO = 'bottling_undo'
    KIND_UNDO = 'undo'
    KIND_RETURN_TO_BULK = 'return_to_bulk'
    KIND_CHOICES = [
        (KIND_ENTRY, 'Entrada'),
        (KIND_ADJUSTMENT, 'Ajuste'),
        (KIND_LOSS, 'Perda'),
        (KIND_SALE, 'Saída por venda'),
        (KIND_REVERSAL, 'Estorno de venda'),
        (KIND_BOTTLING, 'Engarrafamento'),
        (KIND_BOTTLING_UNDO, 'Estorno de engarrafamento'),
        (KIND_UNDO, 'Operação desfeita'),
        (KIND_RETURN_TO_BULK, 'Devolvido ao estoque bruto'),
    ]
    # Movimentos lançados manualmente, que o dono pode desfazer por estorno.
    UNDOABLE_KINDS = (KIND_ENTRY, KIND_ADJUSTMENT, KIND_LOSS)

    business = models.ForeignKey(
        Business,
        verbose_name='Empresa',
        on_delete=models.CASCADE,
        related_name='stock_movements',
    )
    reverses = models.OneToOneField(
        'self', verbose_name='Estorna o movimento', on_delete=models.PROTECT,
        related_name='reversed_by', null=True, blank=True,
    )
    product = models.ForeignKey(
        Product,
        verbose_name='Produto',
        on_delete=models.PROTECT,
        related_name='movements',
    )
    kind = models.CharField('Tipo', max_length=20, choices=KIND_CHOICES)
    quantity = models.DecimalField(
        'Quantidade', max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES,
    )
    unit_cost = models.DecimalField(
        'Custo unitário', max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES,
        null=True, blank=True,
    )
    reason = models.CharField('Motivo', max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='Registrado por',
        on_delete=models.PROTECT,
        related_name='stock_movements_created',
    )

    class Meta:
        verbose_name = 'Movimento de estoque'
        verbose_name_plural = 'Movimentos de estoque'
        ordering = ['-created_at', '-pk']
        indexes = [
            models.Index(fields=['business', 'product']),
            models.Index(fields=['business', 'created_at']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(quantity=0), name='stock_movement_quantity_not_zero'
            ),
        ]

    def __str__(self):
        return f'{self.get_kind_display()} {self.quantity} - {self.product.name}'

    @property
    def bottling_ref(self):
        """Engarrafamento que gerou este movimento (ou None)."""
        if self.kind != self.KIND_BOTTLING:
            return None
        return getattr(self, 'bottling', None)

    @property
    def is_undone(self):
        """True quando este movimento já foi desfeito (estorno ou engarrafamento desfeito)."""
        if hasattr(self, 'reversed_by'):
            return True
        bottling = self.bottling_ref
        return bool(bottling and bottling.is_undone)

    @property
    def can_undo(self):
        return self.kind in self.UNDOABLE_KINDS and not self.is_undone

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError('Movimentos de estoque não podem ser alterados.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Movimentos de estoque não podem ser apagados.')


class BulkStock(TimestampedModel):
    """Tanque: estoque a granel de um líquido, sempre em litros."""

    business = models.ForeignKey(
        Business, verbose_name='Empresa', on_delete=models.CASCADE,
        related_name='bulk_stocks',
    )
    name = models.CharField('Nome do líquido', max_length=150)
    is_active = models.BooleanField('Ativo', default=True)

    class Meta:
        verbose_name = 'Tanque (estoque a granel)'
        verbose_name_plural = 'Tanques (estoque a granel)'
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(
                fields=['business', 'name'], name='unique_bulk_stock_name_per_business'
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def balance(self):
        """Saldo em litros: soma dos movimentos do tanque."""
        total = self.movements.aggregate(total=models.Sum('quantity'))['total']
        return total or 0


class BulkMovement(TimestampedModel):
    """Movimento imutável do tanque, em litros e com sinal."""

    KIND_ENTRY = 'entry'
    KIND_LOSS = 'loss'
    KIND_ADJUSTMENT = 'adjustment'
    KIND_BOTTLING = 'bottling'
    KIND_BOTTLING_UNDO = 'bottling_undo'
    KIND_RETURN_FROM_PRODUCT = 'return_from_product'
    KIND_CHOICES = [
        (KIND_ENTRY, 'Entrada'),
        (KIND_LOSS, 'Perda'),
        (KIND_ADJUSTMENT, 'Ajuste'),
        (KIND_BOTTLING, 'Engarrafamento'),
        (KIND_BOTTLING_UNDO, 'Estorno de engarrafamento'),
        (KIND_RETURN_FROM_PRODUCT, 'Devolução de produto inativado'),
    ]

    business = models.ForeignKey(
        Business, verbose_name='Empresa', on_delete=models.CASCADE,
        related_name='bulk_movements',
    )
    bulk_stock = models.ForeignKey(
        BulkStock, verbose_name='Tanque', on_delete=models.PROTECT,
        related_name='movements',
    )
    kind = models.CharField('Tipo', max_length=20, choices=KIND_CHOICES)
    quantity = models.DecimalField(
        'Litros', max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES,
    )
    reason = models.CharField('Motivo', max_length=255, blank=True)
    purchase_amount = models.DecimalField(
        'Valor da compra', max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES,
        null=True, blank=True,
    )
    freight_amount = models.DecimalField(
        'Frete', max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES,
        null=True, blank=True,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name='Registrado por', on_delete=models.PROTECT,
        related_name='bulk_movements_created',
    )

    class Meta:
        verbose_name = 'Movimento do tanque'
        verbose_name_plural = 'Movimentos do tanque'
        ordering = ['-created_at', '-pk']
        indexes = [
            models.Index(fields=['business', 'bulk_stock']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(quantity=0), name='bulk_movement_quantity_not_zero'
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(purchase_amount__isnull=True) | models.Q(purchase_amount__gte=0)
                ),
                name='bulk_movement_purchase_not_negative',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(freight_amount__isnull=True) | models.Q(freight_amount__gte=0)
                ),
                name='bulk_movement_freight_not_negative',
            ),
        ]

    def __str__(self):
        return f'{self.get_kind_display()} {self.quantity} L - {self.bulk_stock.name}'

    @property
    def total_cost(self):
        """Compra + frete (None quando nenhum valor foi informado)."""
        if self.purchase_amount is None and self.freight_amount is None:
            return None
        return (self.purchase_amount or 0) + (self.freight_amount or 0)

    @property
    def cost_per_liter(self):
        total = self.total_cost
        if total is None or self.quantity <= 0:
            return None
        return (total / self.quantity).quantize(MONEY_CENT)

    @property
    def bottling_ref(self):
        """Engarrafamento que gerou esta baixa do tanque (ou None)."""
        if self.kind != self.KIND_BOTTLING:
            return None
        return getattr(self, 'bottling', None)

    @property
    def is_undone(self):
        bottling = self.bottling_ref
        return bool(bottling and bottling.is_undone)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError('Movimentos do tanque não podem ser alterados.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError('Movimentos do tanque não podem ser apagados.')


class Bottling(TimestampedModel):
    """
    Engarrafamento: abate litros do tanque e soma unidades ao estoque de
    venda. Guarda os movimentos gerados; desfazer gera estornos.
    """

    business = models.ForeignKey(
        Business, verbose_name='Empresa', on_delete=models.CASCADE,
        related_name='bottlings',
    )
    product = models.ForeignKey(
        Product, verbose_name='Produto', on_delete=models.PROTECT,
        related_name='bottlings',
    )
    bulk_stock = models.ForeignKey(
        BulkStock, verbose_name='Tanque', on_delete=models.PROTECT,
        related_name='bottlings',
    )
    units = models.PositiveIntegerField('Unidades')
    volume_per_unit = models.DecimalField(
        'Litros por unidade', max_digits=QUANTITY_MAX_DIGITS,
        decimal_places=QUANTITY_DECIMAL_PLACES,
    )
    liters = models.DecimalField(
        'Total de litros', max_digits=QUANTITY_MAX_DIGITS,
        decimal_places=QUANTITY_DECIMAL_PLACES,
    )
    bulk_movement = models.OneToOneField(
        BulkMovement, verbose_name='Baixa do tanque', on_delete=models.PROTECT,
        related_name='bottling',
    )
    stock_movement = models.OneToOneField(
        StockMovement, verbose_name='Entrada no estoque de venda', on_delete=models.PROTECT,
        related_name='bottling',
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name='Engarrafado por', on_delete=models.PROTECT,
        related_name='bottlings_created',
    )
    undone_at = models.DateTimeField('Desfeito em', null=True, blank=True)
    undone_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name='Desfeito por', on_delete=models.PROTECT,
        related_name='bottlings_undone', null=True, blank=True,
    )
    undo_bulk_movement = models.OneToOneField(
        BulkMovement, verbose_name='Estorno no tanque', on_delete=models.PROTECT,
        related_name='bottling_undo', null=True, blank=True,
    )
    undo_stock_movement = models.OneToOneField(
        StockMovement, verbose_name='Estorno no estoque de venda', on_delete=models.PROTECT,
        related_name='bottling_undo', null=True, blank=True,
    )

    class Meta:
        verbose_name = 'Engarrafamento'
        verbose_name_plural = 'Engarrafamentos'
        ordering = ['-created_at', '-pk']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(units__gt=0), name='bottling_units_positive'
            ),
            models.CheckConstraint(
                condition=models.Q(liters__gt=0), name='bottling_liters_positive'
            ),
        ]

    def __str__(self):
        return f'{self.units} x {self.product.name} ({self.liters} L)'

    @property
    def is_undone(self):
        return self.undone_at is not None
