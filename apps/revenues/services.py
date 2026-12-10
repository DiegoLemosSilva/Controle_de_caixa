"""
Regras de negócio das Receitas.

Todos os totais de "dinheiro que entrou" do sistema saem daqui: apenas
receitas ativas (não canceladas) são somadas. O valor líquido é sempre
o bruto menos a taxa, calculada com arredondamento "meio para cima" em
centavos e gravada no lançamento (a taxa da época nunca é recalculada).
"""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import CardMachine, Revenue

ZERO = Decimal('0.00')
CENT = Decimal('0.01')
MAX_GROSS_AMOUNT = Decimal('9999999999.99')


def _to_money(value):
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError('Informe um valor válido.')
    if not amount.is_finite():
        raise ValidationError('Informe um valor válido.')
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def calculate_fee(gross_amount, rate):
    """Retorna (taxa, líquido) para um valor bruto e uma taxa percentual."""
    gross_amount = _to_money(gross_amount)
    rate = Decimal(rate or 0)
    fee = (gross_amount * rate / Decimal('100')).quantize(CENT, rounding=ROUND_HALF_UP)
    return fee, gross_amount - fee


def active_revenues(business):
    return Revenue.objects.filter(business=business, status=Revenue.STATUS_ACTIVE)


def create_revenue(business, user, date, method, gross_amount, machine=None, description=''):
    """
    Lança uma receita. Cartão exige maquininha ativa da mesma empresa; a
    taxa é copiada da maquininha no momento do lançamento. Dinheiro e Pix
    não têm maquininha nem taxa.
    """
    if method not in dict(Revenue.METHOD_CHOICES):
        raise ValidationError('Forma de recebimento inválida.')
    if date is None:
        raise ValidationError('Informe a data da receita.')

    gross_amount = _to_money(gross_amount)
    if gross_amount <= 0:
        raise ValidationError('O valor da receita deve ser maior que zero.')
    if gross_amount > MAX_GROSS_AMOUNT:
        raise ValidationError('O valor da receita excede o limite permitido.')

    if method in Revenue.CARD_METHODS:
        if machine is None:
            raise ValidationError('Escolha a maquininha para receitas no cartão.')
        if machine.business_id != business.pk:
            raise ValidationError('Maquininha inválida.')
        if not machine.is_active:
            raise ValidationError('A maquininha escolhida está inativa.')
        fee_rate = machine.rate_for(method)
    else:
        if machine is not None:
            raise ValidationError('Dinheiro e Pix não utilizam maquininha.')
        fee_rate = Decimal('0.00')

    fee_amount, net_amount = calculate_fee(gross_amount, fee_rate)
    if net_amount <= 0:
        raise ValidationError('O valor líquido da receita deve ser maior que zero.')

    return Revenue.objects.create(
        business=business,
        date=date,
        method=method,
        machine=machine,
        gross_amount=gross_amount,
        fee_rate=fee_rate,
        fee_amount=fee_amount,
        net_amount=net_amount,
        description=(description or '').strip(),
        created_by=user,
    )


@transaction.atomic
def cancel_revenue(revenue, user):
    """Cancela a receita preservando o histórico. Não permite cancelar duas vezes."""
    revenue = Revenue.objects.select_for_update().get(pk=revenue.pk, business=revenue.business)
    if revenue.is_cancelled:
        raise ValidationError('Esta receita já foi cancelada.')
    revenue.status = Revenue.STATUS_CANCELLED
    revenue.cancelled_at = timezone.now()
    revenue.cancelled_by = user
    revenue.save(update_fields=['status', 'cancelled_at', 'cancelled_by', 'updated_at'])
    return revenue


@transaction.atomic
def delete_revenue(revenue):
    """
    Exclui definitivamente uma receita JÁ CANCELADA. Receitas ativas não
    podem ser excluídas (devem ser canceladas antes), preservando a regra
    de cancelamento auditável. Receitas canceladas não entram em nenhum
    total, então a exclusão não altera indicadores.
    """
    revenue = Revenue.objects.select_for_update().get(pk=revenue.pk, business=revenue.business)
    if not revenue.is_cancelled:
        raise ValidationError('Cancele a receita antes de excluí-la.')
    revenue.delete()


def totals(business, start_date, end_date):
    """Totais bruto, taxa e líquido das receitas ativas no período."""
    row = active_revenues(business).filter(
        date__gte=start_date, date__lte=end_date
    ).aggregate(
        gross=Sum('gross_amount'), fee=Sum('fee_amount'), net=Sum('net_amount')
    )
    return {
        'gross': row['gross'] or ZERO,
        'fee': row['fee'] or ZERO,
        'net': row['net'] or ZERO,
    }


def net_total(business, start_date, end_date):
    """Valor líquido que entrou no período (usado nos indicadores)."""
    return totals(business, start_date, end_date)['net']


def totals_by_day(business, start_date, end_date):
    """Retorna {data: {'gross','fee','net'}} apenas para dias com receita."""
    rows = (
        active_revenues(business)
        .filter(date__gte=start_date, date__lte=end_date)
        .values('date')
        .annotate(gross=Sum('gross_amount'), fee=Sum('fee_amount'), net=Sum('net_amount'))
    )
    return {
        row['date']: {'gross': row['gross'], 'fee': row['fee'], 'net': row['net']}
        for row in rows
    }


def net_by_month(business, year):
    """Retorna {mês: líquido} do ano informado."""
    result = defaultdict(lambda: ZERO)
    rows = (
        active_revenues(business)
        .filter(date__year=year)
        .values('date__month')
        .annotate(net=Sum('net_amount'))
    )
    for row in rows:
        result[row['date__month']] = row['net']
    return result


def totals_by_method(business, start_date, end_date):
    """Totais por forma de recebimento no período, na ordem das opções."""
    rows = {
        row['method']: row
        for row in active_revenues(business)
        .filter(date__gte=start_date, date__lte=end_date)
        .values('method')
        .annotate(gross=Sum('gross_amount'), fee=Sum('fee_amount'), net=Sum('net_amount'))
    }
    result = []
    for code, label in Revenue.METHOD_CHOICES:
        row = rows.get(code)
        result.append({
            'method': code,
            'label': label,
            'gross': row['gross'] if row else ZERO,
            'fee': row['fee'] if row else ZERO,
            'net': row['net'] if row else ZERO,
        })
    return result


def active_machines(business):
    return CardMachine.objects.filter(business=business, is_active=True)


# --- Indicadores do período (usados pela assistente de IA) -------------

def paid_expenses_total(business, start_date, end_date):
    """Valor das despesas efetivamente pagas (contas a pagar) no período."""
    from apps.payables.models import PayablePayment

    qs = PayablePayment.objects.filter(
        payable__business=business,
        paid_at__date__gte=start_date,
        paid_at__date__lte=end_date,
    ).exclude(status=PayablePayment.STATUS_CANCELLED)
    return qs.aggregate(total=Sum('amount'))['total'] or ZERO


def pending_receivables_total(business):
    """Soma do saldo em aberto de fiado de todos os clientes (apenas controle)."""
    from apps.receivables.models import Receivable

    total = ZERO
    for receivable in Receivable.objects.filter(business=business, status=Receivable.STATUS_OPEN):
        total += receivable.balance
    return total


def pending_payables_total(business):
    """Soma do saldo em aberto das contas a pagar, na data atual."""
    from apps.payables.models import Payable

    qs = Payable.objects.filter(business=business).exclude(
        status__in=[Payable.STATUS_PAID, Payable.STATUS_CANCELLED]
    )
    total = ZERO
    for payable in qs:
        total += payable.balance
    return total


def build_summary(business, start_date, end_date):
    """Resumo de indicadores do período: receitas (bruto, taxa, líquido) e despesas."""
    period = totals(business, start_date, end_date)
    return {
        'start_date': start_date,
        'end_date': end_date,
        'gross': period['gross'],
        'fee': period['fee'],
        'net': period['net'],
        'paid_expenses': paid_expenses_total(business, start_date, end_date),
        'pending_receivables': pending_receivables_total(business),
        'pending_payables': pending_payables_total(business),
    }
