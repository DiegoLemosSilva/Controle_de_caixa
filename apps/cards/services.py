"""
Regras de negócio dos cartões de crédito.

- Cada fatura (cartão + vencimento) tem uma conta a pagar (`Payable`) ligada,
  criada na primeira compra. É essa conta que aparece nos gastos.
- O valor da conta é sempre recalculado das compras ativas; nunca é digitado.
- Remover uma compra preserva o histórico (não apaga).
- Fatura já paga não aceita mudanças: reabra a conta em Contas a pagar antes.
"""

import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.businesses.models import Business
from apps.payables.models import Payable

from .models import CardInvoice, CardPurchase, CreditCard

ZERO = Decimal('0.00')
CENT = Decimal('0.01')
MAX_AMOUNT = Decimal('9999999999.99')
PAID_MESSAGE = (
    'Esta fatura já está paga. Reabra a conta em Contas a pagar para alterá-la.'
)


def _to_money(value):
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError('Informe um valor válido.')
    if not amount.is_finite():
        raise ValidationError('Informe um valor válido.')
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def due_date_for(card, year, month):
    """Vencimento do cartão no mês; dias além do fim do mês recuam para o último dia."""
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(card.due_day, last_day))


def default_period(card, today=None):
    """(ano, mês) da próxima fatura a vencer: este mês se ainda não venceu, senão o próximo."""
    today = today or timezone.localdate()
    year, month = today.year, today.month
    if due_date_for(card, year, month) < today:
        index = year * 12 + month
        year, month = divmod(index, 12)
        month += 1
    return year, month


def normalize_period(year, month):
    """Normaliza mês fora de 1-12 (navegação) e limita o ano."""
    year, month = divmod(year * 12 + (month - 1), 12)
    month += 1
    if not 1900 <= year <= 9998:
        raise ValidationError('Informe um ano entre 1900 e 9998.')
    return year, month


def get_invoice(business, card, year, month):
    """Fatura existente do mês ou None (sem criar nada)."""
    return CardInvoice.objects.filter(
        business=business, card=card, due_date=due_date_for(card, year, month),
    ).select_related('payable').first()


def invoice_total(invoice):
    total = invoice.active_purchases().aggregate(t=Sum('amount'))['t']
    return total or ZERO


def _invoice_description(card, due_date):
    return f'Fatura {card.name} {due_date:%m/%Y}'


def _sync_payable(invoice, user):
    """Atualiza a conta a pagar com o total das compras ativas."""
    total = invoice_total(invoice)
    payable = invoice.payable
    if payable is None:
        if total <= 0:
            return None
        payable = Payable.objects.create(
            business=invoice.business,
            description=_invoice_description(invoice.card, invoice.due_date),
            supplier_name=invoice.card.name,
            original_amount=total,
            due_date=invoice.due_date,
            created_by=user,
        )
        invoice.payable = payable
        invoice.save(update_fields=['payable', 'updated_at'])
        return payable
    payable = Payable.objects.select_for_update().get(pk=payable.pk)
    if total <= 0:
        payable.status = Payable.STATUS_CANCELLED
        payable.save(update_fields=['status', 'updated_at'])
    else:
        payable.original_amount = total
        if payable.status == Payable.STATUS_CANCELLED:
            payable.status = Payable.STATUS_PENDING
        payable.save(update_fields=['original_amount', 'status', 'updated_at'])
    return payable


def _ensure_editable(invoice):
    if invoice.payable_id and invoice.payable.status == Payable.STATUS_PAID:
        raise ValidationError(PAID_MESSAGE)


@transaction.atomic
def create_card(business, name, due_day):
    name = (name or '').strip()
    if not name:
        raise ValidationError('Informe o nome do cartão.')
    if not isinstance(due_day, int) or not 1 <= due_day <= 31:
        raise ValidationError('O dia do vencimento deve estar entre 1 e 31.')
    Business.objects.select_for_update().get(pk=business.pk)
    if CreditCard.objects.filter(business=business, name__iexact=name).exists():
        raise ValidationError('Já existe um cartão com esse nome.')
    return CreditCard.objects.create(business=business, name=name, due_day=due_day)


@transaction.atomic
def add_purchase(business, user, card, year, month, purchase_date, description, amount):
    """Lança uma compra na fatura do mês (criando fatura e conta se preciso)."""
    Business.objects.select_for_update().get(pk=business.pk)
    if card.business_id != business.pk:
        raise ValidationError('Cartão inválido.')
    card = CreditCard.objects.get(pk=card.pk, business=business)
    if not card.is_active:
        raise ValidationError('O cartão está inativo.')
    year, month = normalize_period(year, month)
    description = (description or '').strip()
    if not description:
        raise ValidationError('Informe a descrição da compra.')
    if purchase_date is None:
        raise ValidationError('Informe a data da compra.')
    amount = _to_money(amount)
    if amount <= 0:
        raise ValidationError('O valor da compra deve ser maior que zero.')
    due_date = due_date_for(card, year, month)
    invoice, _ = CardInvoice.objects.select_for_update().get_or_create(
        card=card, due_date=due_date, defaults={'business': business},
    )
    _ensure_editable(invoice)
    if invoice_total(invoice) + amount > MAX_AMOUNT:
        raise ValidationError('O total da fatura excede o limite permitido.')
    purchase = CardPurchase.objects.create(
        business=business, invoice=invoice, date=purchase_date,
        description=description[:255], amount=amount, created_by=user,
    )
    _sync_payable(invoice, user)
    return purchase


@transaction.atomic
def remove_purchase(business, user, purchase):
    """Remove (sem apagar) uma compra e recalcula a fatura."""
    Business.objects.select_for_update().get(pk=business.pk)
    try:
        purchase = CardPurchase.objects.select_for_update(of=('self',)).select_related(
            'invoice', 'invoice__card', 'invoice__payable',
        ).get(pk=purchase.pk, business=business)
    except CardPurchase.DoesNotExist:
        raise ValidationError('Compra inválida.')
    if purchase.is_removed:
        raise ValidationError('Esta compra já foi removida.')
    _ensure_editable(purchase.invoice)
    purchase.removed_at = timezone.now()
    purchase.removed_by = user
    purchase.save(update_fields=['removed_at', 'removed_by', 'updated_at'])
    _sync_payable(purchase.invoice, user)
    return purchase
