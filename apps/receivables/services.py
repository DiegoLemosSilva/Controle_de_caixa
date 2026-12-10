"""
Regras de negócio do fiado (recebíveis).

O fiado é apenas controle do que o cliente deve. Registrar o pagamento de
um fiado abate a dívida, mas NÃO gera receita: o dinheiro só entra nos
totais quando lançado em Receitas (apps.revenues).
"""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Receivable, ReceivablePayment

MAX_AMOUNT = Decimal('9999999999.99')


def _positive_amount(value):
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError('Informe um valor válido.')
    if not amount.is_finite() or amount <= 0:
        raise ValidationError('O valor deve ser maior que zero.')
    if amount > MAX_AMOUNT:
        raise ValidationError('O valor excede o limite permitido.')
    return amount.quantize(Decimal('0.01'))


def create_receivable(business, customer, amount, date, description=''):
    """Lança um fiado diretamente para um cliente ativo da mesma empresa."""
    if customer is None or customer.business_id != business.pk:
        raise ValidationError('Cliente inválido.')
    if not customer.is_active:
        raise ValidationError('O cliente está inativo.')
    if date is None:
        raise ValidationError('Informe a data do fiado.')
    amount = _positive_amount(amount)
    return Receivable.objects.create(
        business=business,
        customer=customer,
        date=date,
        description=(description or '').strip(),
        original_amount=amount,
    )


def register_customer_payment(customer, user, amount, method, paid_at):
    """
    Registra o pagamento de um valor do cliente, distribuindo-o entre os
    fiados em aberto, do mais antigo para o mais novo (FIFO).

    Não permite pagar mais que o saldo total devido. Cada fiado afetado
    recebe seu próprio ReceivablePayment, preservando o histórico.
    Não cria receita: lance o dinheiro em Receitas, se for o caso.
    """
    amount = _positive_amount(amount)

    with transaction.atomic():
        open_receivables = list(
            Receivable.objects.select_for_update().filter(
                business=customer.business, customer=customer, status=Receivable.STATUS_OPEN
            ).order_by('date', 'created_at', 'pk')
        )
        total_open_balance = sum((r.balance for r in open_receivables), Decimal('0.00'))

        if amount > total_open_balance:
            raise ValidationError(
                'O valor do pagamento não pode ser maior que o saldo total devido pelo cliente.'
            )

        remaining = amount
        payments = []
        for receivable in open_receivables:
            if remaining <= 0:
                break

            portion = min(remaining, receivable.balance)
            if portion <= 0:
                continue

            payment = ReceivablePayment.objects.create(
                receivable=receivable,
                amount=portion,
                method=method,
                paid_at=paid_at,
                received_by=user,
            )
            payments.append(payment)

            if receivable.balance <= 0:
                receivable.status = Receivable.STATUS_PAID
                receivable.save(update_fields=['status', 'updated_at'])

            remaining -= portion

        return payments


def register_payment(receivable, user, amount, method, paid_at):
    """Registra o pagamento (parcial ou total) de um fiado em aberto."""
    amount = _positive_amount(amount)

    with transaction.atomic():
        receivable = Receivable.objects.select_for_update().get(
            pk=receivable.pk, business=receivable.business
        )
        if receivable.status == Receivable.STATUS_CANCELLED:
            raise ValidationError('Não é possível receber um fiado cancelado.')

        if amount > receivable.balance:
            raise ValidationError(
                'O valor do pagamento não pode ser maior que o saldo devido pelo cliente.'
            )

        payment = ReceivablePayment.objects.create(
            receivable=receivable,
            amount=amount,
            method=method,
            paid_at=paid_at,
            received_by=user,
        )

        if receivable.balance <= 0:
            receivable.status = Receivable.STATUS_PAID
            receivable.save(update_fields=['status', 'updated_at'])

        return payment
