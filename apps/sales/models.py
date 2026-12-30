"""
Modelos de comandas (vendas).

A comanda é apenas a origem detalhada da Receita: o dinheiro continua
sendo contado somente em `Revenue`. Cada pagamento de uma comanda fechada
gera uma Receita (ver `services.close_tab`). Preço, nome e custo do produto
são copiados para o item no momento do lançamento.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import models

from apps.businesses.models import Business
from apps.core.constants import MONEY_DECIMAL_PLACES, MONEY_MAX_DIGITS
from apps.core.models import TimestampedModel
from apps.customers.models import Customer
from apps.inventory.models import (
    QUANTITY_DECIMAL_PLACES,
    QUANTITY_MAX_DIGITS,
    Product,
    StockMovement,
)
from apps.revenues.models import CardMachine, Revenue

CENT = Decimal('0.01')


class Tab(TimestampedModel):
    """Comanda de uma empresa (mesa, nome do cliente ou número)."""

    STATUS_OPEN = 'open'
    STATUS_CLOSED = 'closed'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_OPEN, 'Aberta'),
        (STATUS_CLOSED, 'Fechada'),
        (STATUS_CANCELLED, 'Cancelada'),
    ]

    business = models.ForeignKey(
        Business, verbose_name='Empresa', on_delete=models.CASCADE, related_name='tabs',
    )
    number = models.PositiveIntegerField('Número')
    customer = models.ForeignKey(
        Customer, verbose_name='Cliente', on_delete=models.PROTECT,
        related_name='tabs', null=True, blank=True,
    )
    label = models.CharField('Identificação', max_length=100, blank=True)
    status = models.CharField(
        'Situação', max_length=20, choices=STATUS_CHOICES, default=STATUS_OPEN,
    )
    opened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name='Aberta por', on_delete=models.PROTECT,
        related_name='tabs_opened',
    )
    closed_at = models.DateTimeField('Fechada em', null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name='Fechada por', on_delete=models.PROTECT,
        related_name='tabs_closed', null=True, blank=True,
    )
    cancelled_at = models.DateTimeField('Cancelada em', null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name='Cancelada por', on_delete=models.PROTECT,
        related_name='tabs_cancelled', null=True, blank=True,
    )

    class Meta:
        verbose_name = 'Comanda'
        verbose_name_plural = 'Comandas'
        ordering = ['-number']
        indexes = [
            models.Index(fields=['business', 'status']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['business', 'number'], name='unique_tab_number_per_business'
            ),
        ]

    def __str__(self):
        return f'Comanda #{self.number}' + (f' - {self.display_name}' if self.display_name else '')

    @property
    def display_name(self):
        """Nome do cliente (ou a identificação, nas comandas antigas sem cliente)."""
        if self.customer_id:
            return self.customer.name
        return self.label

    @property
    def is_open(self):
        return self.status == self.STATUS_OPEN

    @property
    def is_closed(self):
        return self.status == self.STATUS_CLOSED

    @property
    def is_cancelled(self):
        return self.status == self.STATUS_CANCELLED

    def active_items(self):
        return self.items.filter(removed_at__isnull=True)

    @property
    def total(self):
        """Soma dos subtotais dos itens ativos (cada subtotal arredondado em centavos)."""
        return sum((item.subtotal for item in self.active_items()), Decimal('0.00'))

    @property
    def paid_total(self):
        return sum((p.amount for p in self.payments.all()), Decimal('0.00'))


class TabItem(TimestampedModel):
    """Item lançado na comanda, com nome, preço e custo copiados do produto."""

    tab = models.ForeignKey(
        Tab, verbose_name='Comanda', on_delete=models.CASCADE, related_name='items',
    )
    product = models.ForeignKey(
        Product, verbose_name='Produto', on_delete=models.PROTECT, related_name='tab_items',
    )
    product_name = models.CharField('Nome do produto', max_length=150)
    unit = models.CharField('Unidade', max_length=5)
    unit_price = models.DecimalField(
        'Preço unitário', max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES,
    )
    unit_cost = models.DecimalField(
        'Custo unitário', max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES,
        null=True, blank=True,
    )
    unit_volume = models.DecimalField(
        'Litros por unidade', max_digits=QUANTITY_MAX_DIGITS,
        decimal_places=QUANTITY_DECIMAL_PLACES, null=True, blank=True,
    )
    quantity = models.DecimalField(
        'Quantidade', max_digits=QUANTITY_MAX_DIGITS, decimal_places=QUANTITY_DECIMAL_PLACES,
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name='Lançado por', on_delete=models.PROTECT,
        related_name='tab_items_added',
    )
    movement = models.OneToOneField(
        StockMovement, verbose_name='Baixa de estoque', on_delete=models.PROTECT,
        related_name='tab_item', null=True, blank=True,
    )
    removed_at = models.DateTimeField('Removido em', null=True, blank=True)
    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name='Removido por', on_delete=models.PROTECT,
        related_name='tab_items_removed', null=True, blank=True,
    )
    reversal_movement = models.OneToOneField(
        StockMovement, verbose_name='Estorno de estoque', on_delete=models.PROTECT,
        related_name='tab_item_reversed', null=True, blank=True,
    )

    class Meta:
        verbose_name = 'Item de comanda'
        verbose_name_plural = 'Itens de comanda'
        ordering = ['created_at', 'pk']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0), name='tab_item_quantity_positive'
            ),
            models.CheckConstraint(
                condition=models.Q(unit_price__gt=0), name='tab_item_unit_price_positive'
            ),
        ]

    def __str__(self):
        return f'{self.quantity} x {self.product_name}'

    @property
    def is_removed(self):
        return self.removed_at is not None

    @property
    def subtotal(self):
        return (self.quantity * self.unit_price).quantize(CENT, rounding=ROUND_HALF_UP)


class TabPayment(TimestampedModel):
    """Parte do pagamento de uma comanda; cada uma gera uma Receita."""

    tab = models.ForeignKey(
        Tab, verbose_name='Comanda', on_delete=models.CASCADE, related_name='payments',
    )
    method = models.CharField('Forma de pagamento', max_length=20, choices=Revenue.METHOD_CHOICES)
    machine = models.ForeignKey(
        CardMachine, verbose_name='Maquininha', on_delete=models.PROTECT,
        related_name='tab_payments', null=True, blank=True,
    )
    amount = models.DecimalField(
        'Valor', max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES,
    )
    revenue = models.OneToOneField(
        Revenue, verbose_name='Receita gerada', on_delete=models.PROTECT,
        related_name='tab_payment',
    )

    class Meta:
        verbose_name = 'Pagamento de comanda'
        verbose_name_plural = 'Pagamentos de comanda'
        ordering = ['pk']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name='tab_payment_amount_positive'
            ),
        ]

    def __str__(self):
        return f'{self.tab} - {self.get_method_display()} - R$ {self.amount}'
