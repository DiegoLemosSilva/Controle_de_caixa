"""
Regras de negócio das receitas recorrentes (fixa mensal, semanal e parcelada).

Uma série gera PREVISÕES (ScheduledRevenue) e nunca dinheiro que entrou:
as previsões não entram em nenhum total de receita. Somente ao confirmar
o recebimento é criada uma Revenue real, com a forma de recebimento e a
taxa da época (reutiliza `create_revenue`).

Sem jobs em background (AGENTS.md): as próximas previsões de séries fixas e
semanais são geradas sob demanda, de forma idempotente (nunca duplicam uma
data já existente, inclusive previsões recebidas ou canceladas).
"""

import calendar
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import RevenueSeries, ScheduledRevenue
from .services import cancel_revenue, create_revenue

FIXED_GENERATION_MONTHS_AHEAD = 2
WEEKLY_GENERATION_WEEKS_AHEAD = 8


def _last_day_of_month(year, month):
    return calendar.monthrange(year, month)[1]


def _add_months(base_date, months):
    month_index = base_date.month - 1 + months
    year = base_date.year + month_index // 12
    month = month_index % 12 + 1
    day = min(base_date.day, _last_day_of_month(year, month))
    return date(year, month, day)


def _to_amount(value):
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError('Informe um valor válido.')
    if not amount.is_finite() or amount <= 0:
        raise ValidationError('O valor deve ser maior que zero.')
    return amount


# --- Criação -----------------------------------------------------------

def create_single_scheduled(business, user, description, amount, due_date):
    """Receita prevista avulsa (sem série)."""
    amount = _to_amount(amount)
    if due_date is None:
        raise ValidationError('Informe a data prevista.')
    scheduled = ScheduledRevenue(
        business=business,
        description=description,
        expected_amount=amount,
        due_date=due_date,
        created_by=user,
    )
    scheduled.full_clean(exclude=['series', 'revenue', 'installment_number', 'scheduled_date'])
    scheduled.save()
    return scheduled


@transaction.atomic
def create_series(business, user, kind, description, amount, start_date,
                  day_of_month=None, weekday=None, total_installments=None):
    """Cria a série e já gera as previsões iniciais."""
    amount = _to_amount(amount)
    series = RevenueSeries(
        business=business,
        kind=kind,
        description=description,
        amount=amount,
        day_of_month=day_of_month,
        weekday=weekday,
        total_installments=total_installments,
        created_by=user,
    )
    series.full_clean()
    series.save()

    if kind == RevenueSeries.KIND_INSTALLMENT:
        _generate_installments(series, user, start_date)
    elif kind == RevenueSeries.KIND_FIXED:
        generate_fixed_occurrences(series, user, start_date=start_date)
    elif kind == RevenueSeries.KIND_WEEKLY:
        generate_weekly_occurrences(series, user, start_date=start_date)
    return series


def _generate_installments(series, user, start_date):
    for index in range(1, series.total_installments + 1):
        due_date = _add_months(start_date, index - 1)
        ScheduledRevenue.objects.create(
            business=series.business,
            series=series,
            description=f'{series.description} ({index}/{series.total_installments})',
            expected_amount=series.amount,
            due_date=due_date,
            installment_number=index,
            scheduled_date=due_date,
            created_by=user,
        )


# --- Geração sob demanda ----------------------------------------------

def _existing_dates(series):
    """Datas já ocupadas (qualquer situação), para nunca recriar previsões."""
    dates = set(series.occurrences.values_list('scheduled_date', flat=True))
    dates.discard(None)
    dates.update(series.occurrences.values_list('due_date', flat=True))
    return dates


@transaction.atomic
def generate_fixed_occurrences(series, user, start_date=None):
    series = RevenueSeries.objects.select_for_update().get(pk=series.pk)
    if series.kind != RevenueSeries.KIND_FIXED or not series.is_active:
        return []

    today = timezone.localdate()
    first_allowed = start_date or today
    existing = _existing_dates(series)
    created = []

    month_cursor = first_allowed.replace(day=1)
    for _ in range(FIXED_GENERATION_MONTHS_AHEAD + 1):
        year, month = month_cursor.year, month_cursor.month
        day = min(series.day_of_month, _last_day_of_month(year, month))
        due_date = date(year, month, day)
        if due_date >= first_allowed and due_date not in existing:
            created.append(ScheduledRevenue.objects.create(
                business=series.business,
                series=series,
                description=series.description,
                expected_amount=series.amount,
                due_date=due_date,
                scheduled_date=due_date,
                created_by=user,
            ))
            existing.add(due_date)
        month_cursor = _add_months(month_cursor, 1)
    return created


@transaction.atomic
def generate_weekly_occurrences(series, user, start_date=None):
    series = RevenueSeries.objects.select_for_update().get(pk=series.pk)
    if series.kind != RevenueSeries.KIND_WEEKLY or not series.is_active:
        return []

    today = timezone.localdate()
    first_allowed = start_date or today
    existing = _existing_dates(series)
    created = []

    days_ahead = (series.weekday - first_allowed.weekday()) % 7
    cursor = first_allowed + timedelta(days=days_ahead)
    for _ in range(WEEKLY_GENERATION_WEEKS_AHEAD):
        if cursor not in existing:
            created.append(ScheduledRevenue.objects.create(
                business=series.business,
                series=series,
                description=series.description,
                expected_amount=series.amount,
                due_date=cursor,
                scheduled_date=cursor,
                created_by=user,
            ))
            existing.add(cursor)
        cursor += timedelta(days=7)
    return created


def ensure_series_occurrences(business, user):
    """Garante as previsões futuras de todas as séries fixas/semanais ativas."""
    series_qs = RevenueSeries.objects.filter(business=business, is_active=True).exclude(
        kind=RevenueSeries.KIND_INSTALLMENT
    )
    for series in series_qs:
        if series.kind == RevenueSeries.KIND_FIXED:
            generate_fixed_occurrences(series, user)
        elif series.kind == RevenueSeries.KIND_WEEKLY:
            generate_weekly_occurrences(series, user)


# --- Edição e cancelamento ---------------------------------------------

@transaction.atomic
def update_series_and_future_occurrences(series, description, amount):
    """
    Altera o molde e as previsões futuras ainda pendentes e não alteradas
    manualmente. Previsões recebidas, canceladas ou editadas à mão ficam intactas.
    """
    series = RevenueSeries.objects.select_for_update().get(pk=series.pk)
    if series.kind == RevenueSeries.KIND_INSTALLMENT:
        raise ValidationError(
            'Séries parceladas não podem ter valor ou descrição alterados em massa.'
        )
    amount = _to_amount(amount)
    series.description = description
    series.amount = amount
    series.full_clean()
    series.save(update_fields=['description', 'amount', 'updated_at'])

    return series.occurrences.filter(
        due_date__gte=timezone.localdate(),
        detached_from_series=False,
        status=ScheduledRevenue.STATUS_PENDING,
    ).update(description=description, expected_amount=amount)


@transaction.atomic
def cancel_future_occurrences(series):
    """Cancela as previsões futuras pendentes e pausa a geração da série."""
    series = RevenueSeries.objects.select_for_update().get(pk=series.pk)
    count = series.occurrences.filter(
        due_date__gte=timezone.localdate(),
        status=ScheduledRevenue.STATUS_PENDING,
    ).update(status=ScheduledRevenue.STATUS_CANCELLED)
    series.is_active = False
    series.save(update_fields=['is_active', 'updated_at'])
    return count


def _lock_scheduled(scheduled):
    return ScheduledRevenue.objects.select_for_update().select_related('revenue').get(
        pk=scheduled.pk, business_id=scheduled.business_id
    )


@transaction.atomic
def update_scheduled(scheduled, description, amount, due_date):
    """Edita uma previsão pendente. Se divergir do molde, ela se desvincula da série."""
    scheduled = _lock_scheduled(scheduled)
    if scheduled.status != ScheduledRevenue.STATUS_PENDING:
        raise ValidationError('Apenas receitas previstas pendentes podem ser editadas.')
    amount = _to_amount(amount)
    if due_date is None:
        raise ValidationError('Informe a data prevista.')

    diverged = (
        scheduled.description != description
        or scheduled.expected_amount != amount
        or scheduled.due_date != due_date
    )
    scheduled.description = description
    scheduled.expected_amount = amount
    scheduled.due_date = due_date
    if scheduled.series_id and diverged:
        scheduled.detached_from_series = True
    scheduled.full_clean(exclude=['series', 'revenue', 'installment_number', 'scheduled_date'])
    scheduled.save()
    return scheduled


@transaction.atomic
def cancel_scheduled(scheduled):
    """Cancela uma previsão pendente (a data continua ocupada: não é recriada)."""
    scheduled = _lock_scheduled(scheduled)
    if scheduled.status != ScheduledRevenue.STATUS_PENDING:
        raise ValidationError('Apenas receitas previstas pendentes podem ser canceladas.')
    scheduled.status = ScheduledRevenue.STATUS_CANCELLED
    scheduled.save(update_fields=['status', 'updated_at'])
    return scheduled


@transaction.atomic
def delete_scheduled(scheduled):
    """
    Exclui uma previsão avulsa (sem série) que não foi recebida. Previsões de
    série devem ser canceladas, para a data não ser gerada novamente.
    """
    scheduled = _lock_scheduled(scheduled)
    if scheduled.status == ScheduledRevenue.STATUS_RECEIVED:
        raise ValidationError('Desfaça o recebimento antes de excluir a previsão.')
    if scheduled.series_id:
        raise ValidationError('Previsões de uma série devem ser canceladas, não excluídas.')
    scheduled.delete()


@transaction.atomic
def receive_scheduled(scheduled, user, method, received_date=None, machine=None,
                      gross_amount=None):
    """
    Confirma o recebimento: cria a Revenue real (forma de recebimento e taxa
    da época, via `create_revenue`) e marca a previsão como recebida.
    """
    scheduled = _lock_scheduled(scheduled)
    if scheduled.status != ScheduledRevenue.STATUS_PENDING:
        raise ValidationError('Esta receita prevista não está pendente.')

    revenue = create_revenue(
        scheduled.business,
        user,
        received_date or timezone.localdate(),
        method,
        scheduled.expected_amount if gross_amount is None else gross_amount,
        machine=machine,
        description=scheduled.description,
    )
    scheduled.status = ScheduledRevenue.STATUS_RECEIVED
    scheduled.revenue = revenue
    scheduled.received_at = timezone.now()
    scheduled.save(update_fields=['status', 'revenue', 'received_at', 'updated_at'])
    return revenue


@transaction.atomic
def undo_received(scheduled, user):
    """
    Desfaz o recebimento: cancela a Revenue real (histórico preservado, sem
    entrar nos totais) e devolve a previsão para "Prevista".
    """
    scheduled = _lock_scheduled(scheduled)
    if scheduled.status != ScheduledRevenue.STATUS_RECEIVED:
        raise ValidationError('Esta receita prevista não está marcada como recebida.')
    if scheduled.revenue_id and not scheduled.revenue.is_cancelled:
        cancel_revenue(scheduled.revenue, user)
    scheduled.status = ScheduledRevenue.STATUS_PENDING
    scheduled.revenue = None
    scheduled.received_at = None
    scheduled.save(update_fields=['status', 'revenue', 'received_at', 'updated_at'])
    return scheduled
