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

from apps.businesses.models import Business

from .models import CardMachine, Revenue, ScheduledRevenue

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
    return Revenue.objects.filter(
        business=business, status=Revenue.STATUS_ACTIVE, is_received=True
    )


def payment_rate(business, method, machine, amount):
    """Valida a forma e retorna a taxa aplicável no lançamento."""
    if method not in dict(Revenue.METHOD_CHOICES):
        raise ValidationError('Forma de recebimento inválida.')
    gross_amount = _to_money(amount)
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
    return fee_rate


@transaction.atomic
def create_revenue(business, user, date, method, gross_amount, machine=None, description='',
                   is_received=True):
    """Registra receita com taxa fixada no lançamento."""
    Business.objects.select_for_update().get(pk=business.pk)
    if date is None:
        raise ValidationError('Informe a data da receita.')
    gross_amount = _to_money(gross_amount)
    fee_rate = payment_rate(business, method, machine, gross_amount)
    fee_amount, net_amount = calculate_fee(gross_amount, fee_rate)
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
        is_received=is_received,
        received_at=timezone.now() if is_received else None,
        received_by=user if is_received else None,
    )


@transaction.atomic
def receive_day(business, user, day):
    """Confirma, em conjunto, as receitas pendentes da empresa na data."""
    Business.objects.select_for_update().get(pk=business.pk)
    scheduled_items = list(ScheduledRevenue.objects.select_for_update().filter(
        business=business, due_date=day, status=ScheduledRevenue.STATUS_PENDING
    ).order_by('pk'))
    for item in scheduled_items:
        if (item.method not in dict(Revenue.METHOD_CHOICES) or item.fee_rate is None
                or (item.method in Revenue.CARD_METHODS and (
                    item.machine_id is None or item.machine.business_id != business.pk
                ))
                or (item.method not in Revenue.CARD_METHODS and (
                    item.machine_id is not None or item.fee_rate != Decimal('0')
                ))
                or not Decimal('0') <= item.fee_rate <= Decimal('100')):
            raise ValidationError(
                'Há previsões sem forma de pagamento válida neste dia. '
                'Corrija os dados antes de confirmar o dia.'
            )
        fee, net = calculate_fee(item.expected_amount, item.fee_rate)
        if net <= 0:
            raise ValidationError('O valor líquido da receita deve ser maior que zero.')
    now = timezone.now()
    pending = Revenue.objects.filter(
        business=business, date=day, status=Revenue.STATUS_ACTIVE, is_received=False
    )
    count = pending.update(is_received=True, received_at=now, received_by=user, updated_at=now)
    for item in scheduled_items:
        fee, net = calculate_fee(item.expected_amount, item.fee_rate)
        revenue = Revenue.objects.create(
            business=business, date=day, method=item.method, machine_id=item.machine_id,
            gross_amount=item.expected_amount, fee_rate=item.fee_rate, fee_amount=fee,
            net_amount=net, description=item.description, created_by=item.created_by,
            is_received=True, received_at=now, received_by=user,
        )
        item.status = ScheduledRevenue.STATUS_RECEIVED
        item.revenue = revenue
        item.received_at = now
        item.save(update_fields=['status', 'revenue', 'received_at', 'updated_at'])
        count += 1
    if not count:
        raise ValidationError('Não há receitas pendentes para confirmar neste dia.')
    return count


def is_tab_revenue(revenue):
    """True quando a receita foi gerada por uma comanda (apps.sales)."""
    return hasattr(revenue, 'tab_payment')


TAB_REVENUE_MESSAGE = (
    'Esta receita foi gerada por uma comanda. '
    'Para corrigi-la, cancele a comanda.'
)


@transaction.atomic
def cancel_revenue(revenue, user, from_tab=False):
    """
    Cancela a receita preservando o histórico. Não permite cancelar duas vezes.
    Receitas de comanda só podem ser canceladas pelo cancelamento da comanda
    (`from_tab=True`, usado por apps.sales).
    """
    Business.objects.select_for_update().get(pk=revenue.business_id)
    revenue = Revenue.objects.select_for_update().get(pk=revenue.pk, business_id=revenue.business_id)
    if is_tab_revenue(revenue) and not from_tab:
        raise ValidationError(TAB_REVENUE_MESSAGE)
    if revenue.is_cancelled:
        raise ValidationError('Esta receita já foi cancelada.')
    revenue.status = Revenue.STATUS_CANCELLED
    revenue.cancelled_at = timezone.now()
    revenue.cancelled_by = user
    revenue.save(update_fields=['status', 'cancelled_at', 'cancelled_by', 'updated_at'])
    ScheduledRevenue.objects.filter(
        business_id=revenue.business_id, revenue=revenue,
        status=ScheduledRevenue.STATUS_RECEIVED,
    ).update(status=ScheduledRevenue.STATUS_CANCELLED, updated_at=revenue.cancelled_at)
    return revenue


@transaction.atomic
def delete_revenue(revenue, user):
    """
    Exclui uma receita preservando o registro e sua origem (auditoria).
    Uma receita ativa é cancelada e excluída na mesma operação, por isso
    deixa de entrar nos totais.
    """
    Business.objects.select_for_update().get(pk=revenue.business_id)
    revenue = Revenue.objects.select_for_update().get(pk=revenue.pk, business_id=revenue.business_id)
    if is_tab_revenue(revenue):
        raise ValidationError(TAB_REVENUE_MESSAGE)
    if revenue.deleted_at:
        raise ValidationError('Esta receita já foi excluída.')
    if not revenue.is_cancelled:
        revenue = cancel_revenue(revenue, user)
    now = timezone.now()
    revenue.deleted_at = now
    revenue.deleted_by = user
    revenue.save(update_fields=['deleted_at', 'deleted_by', 'updated_at'])
    ScheduledRevenue.objects.filter(
        business_id=revenue.business_id, revenue=revenue,
        status=ScheduledRevenue.STATUS_CANCELLED, deleted_at__isnull=True,
    ).update(deleted_at=now, deleted_by=user, updated_at=now)


@transaction.atomic
def update_revenue(revenue, date, method, gross_amount, machine=None, description=''):
    """
    Edita uma receita ativa (recebida ou a receber). Se a forma de
    recebimento e a maquininha não mudaram, a taxa da época é preservada e só
    o valor da taxa é recalculado; se mudaram, a taxa vigente da maquininha é
    aplicada. Receitas canceladas ou excluídas não podem ser editadas.
    """
    Business.objects.select_for_update().get(pk=revenue.business_id)
    revenue = Revenue.objects.select_for_update().get(pk=revenue.pk, business_id=revenue.business_id)
    if is_tab_revenue(revenue):
        raise ValidationError(TAB_REVENUE_MESSAGE)
    if revenue.is_cancelled or revenue.deleted_at:
        raise ValidationError('Somente receitas ativas podem ser editadas.')
    if date is None:
        raise ValidationError('Informe a data da receita.')
    gross_amount = _to_money(gross_amount)
    machine_id = machine.pk if machine else None
    if method == revenue.method and machine_id == revenue.machine_id:
        if gross_amount <= 0:
            raise ValidationError('O valor da receita deve ser maior que zero.')
        if gross_amount > MAX_GROSS_AMOUNT:
            raise ValidationError('O valor da receita excede o limite permitido.')
        fee_rate = revenue.fee_rate
    else:
        fee_rate = payment_rate(revenue.business, method, machine, gross_amount)
    fee_amount, net_amount = calculate_fee(gross_amount, fee_rate)
    if net_amount <= 0:
        raise ValidationError('O valor líquido da receita deve ser maior que zero.')
    revenue.date = date
    revenue.method = method
    revenue.machine = machine
    revenue.gross_amount = gross_amount
    revenue.fee_rate = fee_rate
    revenue.fee_amount = fee_amount
    revenue.net_amount = net_amount
    revenue.description = (description or '').strip()
    revenue.save(update_fields=[
        'date', 'method', 'machine', 'gross_amount', 'fee_rate', 'fee_amount',
        'net_amount', 'description', 'updated_at',
    ])
    return revenue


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


def pending_revenue_totals(business, start_date, end_date):
    """
    Receitas ainda NÃO recebidas no período (lançamentos "a receber" e
    previsões pendentes). Não são dinheiro que entrou: são usadas apenas
    para o saldo previsto. Previsões já recebidas têm uma Revenue vinculada
    e, portanto, não são contadas aqui (evita contagem dupla).
    """
    gross = fee = net = ZERO
    revenues = Revenue.objects.filter(
        business=business, date__gte=start_date, date__lte=end_date,
        status=Revenue.STATUS_ACTIVE, is_received=False, deleted_at__isnull=True,
    )
    for revenue in revenues:
        gross += revenue.gross_amount
        fee += revenue.fee_amount
        net += revenue.net_amount
    scheduled_items = ScheduledRevenue.objects.filter(
        business=business, due_date__gte=start_date, due_date__lte=end_date,
        status=ScheduledRevenue.STATUS_PENDING, deleted_at__isnull=True,
        revenue__isnull=True,
    )
    for item in scheduled_items:
        item_fee, item_net = calculate_fee(item.expected_amount, item.fee_rate)
        gross += item.expected_amount
        fee += item_fee
        net += item_net
    return {'gross': gross, 'fee': fee, 'net': net}


def month_balance(business, start_date, end_date):
    """
    Saldo do período = receita líquida recebida + receita líquida a receber
    (prevista) − gastos (pagos + a pagar, exceto cancelados).
    """
    from apps.payables.models import Payable

    received = totals(business, start_date, end_date)
    pending = pending_revenue_totals(business, start_date, end_date)
    expenses_paid = expenses_pending = ZERO
    payables = Payable.objects.filter(
        business=business, due_date__gte=start_date, due_date__lte=end_date,
    ).exclude(status=Payable.STATUS_CANCELLED)
    for payable in payables:
        expenses_paid += payable.paid_amount
        expenses_pending += payable.balance
    expenses_total = expenses_paid + expenses_pending
    return {
        'received': received,
        'pending': pending,
        'expected_net': received['net'] + pending['net'],
        'expenses_paid': expenses_paid,
        'expenses_pending': expenses_pending,
        'expenses_total': expenses_total,
        'balance': received['net'] + pending['net'] - expenses_total,
    }


# --- Indicadores do período (usados pela assistente de IA) -------------

def paid_expenses_total(business, start_date, end_date):
    """Soma das contas a pagar com situação "Paga", pela data de vencimento, no período."""
    from apps.payables.models import Payable

    qs = Payable.objects.filter(
        business=business,
        status=Payable.STATUS_PAID,
        due_date__gte=start_date,
        due_date__lte=end_date,
    )
    return qs.aggregate(total=Sum('original_amount'))['total'] or ZERO


def pending_receivables_total(business):
    """Soma do saldo em aberto de fiado de todos os clientes (apenas controle)."""
    from apps.receivables.models import Receivable

    total = ZERO
    for receivable in Receivable.objects.filter(business=business, status=Receivable.STATUS_OPEN):
        total += receivable.balance
    return total


def pending_payables_total(business):
    """Soma das contas a pagar ainda não pagas (exclui canceladas)."""
    from apps.payables.models import Payable

    qs = Payable.objects.filter(business=business, status=Payable.STATUS_PENDING)
    return qs.aggregate(total=Sum('original_amount'))['total'] or ZERO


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
