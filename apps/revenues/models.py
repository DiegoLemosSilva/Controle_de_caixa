"""
Modelos de Receitas e maquininhas de cartão.

Receita é o único registro de dinheiro que efetivamente entrou no
negócio. Cada lançamento guarda o valor bruto (o que o cliente pagou),
a taxa aplicada na época e o valor líquido (bruto menos taxa). Mudar a
taxa de uma maquininha nunca altera lançamentos antigos.

Receitas canceladas são preservadas para auditoria e ignoradas nos
totais (ver AGENTS.md, seção 16).
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.businesses.models import Business
from apps.core.constants import MONEY_DECIMAL_PLACES, MONEY_MAX_DIGITS
from apps.core.models import TimestampedModel

RATE_MAX_DIGITS = 5
RATE_DECIMAL_PLACES = 2


class CardMachine(TimestampedModel):
    """Maquininha de cartão com taxas percentuais de débito e crédito."""

    business = models.ForeignKey(
        Business,
        verbose_name='Empresa',
        on_delete=models.CASCADE,
        related_name='card_machines',
    )
    name = models.CharField('Nome', max_length=100)
    debit_rate = models.DecimalField(
        'Taxa do débito (%)',
        max_digits=RATE_MAX_DIGITS,
        decimal_places=RATE_DECIMAL_PLACES,
        default=0,
    )
    credit_rate = models.DecimalField(
        'Taxa do crédito (%)',
        max_digits=RATE_MAX_DIGITS,
        decimal_places=RATE_DECIMAL_PLACES,
        default=0,
    )
    is_active = models.BooleanField('Ativa', default=True)

    class Meta:
        verbose_name = 'Maquininha'
        verbose_name_plural = 'Maquininhas'
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(
                fields=['business', 'name'], name='unique_card_machine_name_per_business'
            ),
            models.CheckConstraint(
                condition=models.Q(debit_rate__gte=0, debit_rate__lte=100),
                name='card_machine_debit_rate_between_0_and_100',
            ),
            models.CheckConstraint(
                condition=models.Q(credit_rate__gte=0, credit_rate__lte=100),
                name='card_machine_credit_rate_between_0_and_100',
            ),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        for label, value in (('débito', self.debit_rate), ('crédito', self.credit_rate)):
            if value is not None and not 0 <= value <= 100:
                raise ValidationError(f'A taxa do {label} deve estar entre 0 e 100%.')

    def rate_for(self, method):
        """Taxa percentual aplicável ao método informado."""
        if method == Revenue.METHOD_DEBIT:
            return self.debit_rate
        if method == Revenue.METHOD_CREDIT:
            return self.credit_rate
        return 0


class Revenue(TimestampedModel):
    """Dinheiro que entrou em um dia, com valor bruto, taxa e valor líquido."""

    METHOD_CASH = 'dinheiro'
    METHOD_PIX = 'pix'
    METHOD_DEBIT = 'debito'
    METHOD_CREDIT = 'credito'
    METHOD_CHOICES = [
        (METHOD_CASH, 'Dinheiro'),
        (METHOD_PIX, 'Pix'),
        (METHOD_DEBIT, 'Cartão de débito'),
        (METHOD_CREDIT, 'Cartão de crédito'),
    ]
    CARD_METHODS = (METHOD_DEBIT, METHOD_CREDIT)

    STATUS_ACTIVE = 'active'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_ACTIVE, 'Ativa'),
        (STATUS_CANCELLED, 'Cancelada'),
    ]

    business = models.ForeignKey(
        Business,
        verbose_name='Empresa',
        on_delete=models.CASCADE,
        related_name='revenues',
    )
    date = models.DateField('Data da receita')
    method = models.CharField('Forma de recebimento', max_length=20, choices=METHOD_CHOICES)
    machine = models.ForeignKey(
        CardMachine,
        verbose_name='Maquininha',
        on_delete=models.PROTECT,
        related_name='revenues',
        null=True,
        blank=True,
    )
    gross_amount = models.DecimalField(
        'Valor bruto',
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
    )
    fee_rate = models.DecimalField(
        'Taxa aplicada (%)',
        max_digits=RATE_MAX_DIGITS,
        decimal_places=RATE_DECIMAL_PLACES,
        default=0,
    )
    fee_amount = models.DecimalField(
        'Valor da taxa',
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
        default=0,
    )
    net_amount = models.DecimalField(
        'Valor líquido',
        max_digits=MONEY_MAX_DIGITS,
        decimal_places=MONEY_DECIMAL_PLACES,
    )
    description = models.CharField('Observação', max_length=255, blank=True)
    status = models.CharField(
        'Situação', max_length=20, choices=STATUS_CHOICES, default=STATUS_ACTIVE
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='Lançada por',
        on_delete=models.PROTECT,
        related_name='revenues_created',
    )
    cancelled_at = models.DateTimeField('Cancelada em', null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name='Cancelada por',
        on_delete=models.PROTECT,
        related_name='revenues_cancelled',
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = 'Receita'
        verbose_name_plural = 'Receitas'
        ordering = ['-date', '-created_at']
        indexes = [
            models.Index(fields=['business', 'date']),
            models.Index(fields=['business', 'status']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(gross_amount__gt=0),
                name='revenue_gross_amount_positive',
            ),
            models.CheckConstraint(
                condition=models.Q(fee_amount__gte=0),
                name='revenue_fee_amount_not_negative',
            ),
            models.CheckConstraint(
                condition=models.Q(net_amount__gt=0),
                name='revenue_net_amount_positive',
            ),
        ]

    def __str__(self):
        return f'{self.date:%d/%m/%Y} - {self.get_method_display()} - R$ {self.net_amount}'

    @property
    def is_cancelled(self):
        return self.status == self.STATUS_CANCELLED

    @property
    def is_card(self):
        return self.method in self.CARD_METHODS
