"""
Cartões de crédito, faturas e compras.

A fatura de um cartão é representada por uma conta a pagar (`Payable`) com
vencimento no dia do cartão. O dinheiro só sai (gasto) quando essa conta é
marcada como paga em Contas a pagar; o Planejamento, a Projeção e os
indicadores continuam lendo apenas `Payable`, sem contar a compra duas vezes.
O valor da conta é sempre recalculado a partir das compras ativas da fatura.
"""

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.businesses.models import Business
from apps.core.constants import MONEY_DECIMAL_PLACES, MONEY_MAX_DIGITS
from apps.core.models import TimestampedModel
from apps.payables.models import Payable


class CreditCard(TimestampedModel):
    """Cartão de crédito de uma empresa, com o dia de vencimento da fatura."""

    business = models.ForeignKey(
        Business, verbose_name='Empresa', on_delete=models.CASCADE, related_name='credit_cards',
    )
    name = models.CharField('Nome do cartão', max_length=100)
    due_day = models.PositiveSmallIntegerField(
        'Dia do vencimento',
        validators=[MinValueValidator(1), MaxValueValidator(31)],
    )
    is_active = models.BooleanField('Ativo', default=True)

    class Meta:
        verbose_name = 'Cartão de crédito'
        verbose_name_plural = 'Cartões de crédito'
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(
                fields=['business', 'name'], name='unique_credit_card_name_per_business'
            ),
            models.CheckConstraint(
                condition=models.Q(due_day__gte=1, due_day__lte=31),
                name='credit_card_due_day_range',
            ),
        ]

    def __str__(self):
        return f'{self.name} (vence dia {self.due_day})'


class CardInvoice(TimestampedModel):
    """Fatura de um cartão em um vencimento; o valor vive na conta a pagar ligada."""

    business = models.ForeignKey(
        Business, verbose_name='Empresa', on_delete=models.CASCADE, related_name='card_invoices',
    )
    card = models.ForeignKey(
        CreditCard, verbose_name='Cartão', on_delete=models.PROTECT, related_name='invoices',
    )
    due_date = models.DateField('Vencimento')
    payable = models.OneToOneField(
        Payable, verbose_name='Conta a pagar', on_delete=models.PROTECT,
        related_name='card_invoice', null=True, blank=True,
    )

    class Meta:
        verbose_name = 'Fatura de cartão'
        verbose_name_plural = 'Faturas de cartão'
        ordering = ['-due_date']
        constraints = [
            models.UniqueConstraint(
                fields=['card', 'due_date'], name='unique_card_invoice_per_due_date'
            ),
        ]

    def __str__(self):
        return f'Fatura {self.card.name} - {self.due_date:%m/%Y}'

    def active_purchases(self):
        return self.purchases.filter(removed_at__isnull=True)


class CardPurchase(TimestampedModel):
    """Compra lançada em uma fatura. Nunca é apagada: remover preserva o histórico."""

    business = models.ForeignKey(
        Business, verbose_name='Empresa', on_delete=models.CASCADE, related_name='card_purchases',
    )
    invoice = models.ForeignKey(
        CardInvoice, verbose_name='Fatura', on_delete=models.PROTECT, related_name='purchases',
    )
    date = models.DateField('Data da compra')
    description = models.CharField('Descrição', max_length=255)
    amount = models.DecimalField(
        'Valor', max_digits=MONEY_MAX_DIGITS, decimal_places=MONEY_DECIMAL_PLACES,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name='Lançada por', on_delete=models.PROTECT,
        related_name='card_purchases_created',
    )
    removed_at = models.DateTimeField('Removida em', null=True, blank=True)
    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, verbose_name='Removida por', on_delete=models.PROTECT,
        related_name='card_purchases_removed', null=True, blank=True,
    )

    class Meta:
        verbose_name = 'Compra no cartão'
        verbose_name_plural = 'Compras no cartão'
        ordering = ['-date', '-pk']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name='card_purchase_amount_positive'
            ),
        ]

    def __str__(self):
        return f'{self.description} - R$ {self.amount}'

    @property
    def is_removed(self):
        return self.removed_at is not None
