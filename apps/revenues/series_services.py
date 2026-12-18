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

from apps.businesses.models import Business

from .models import RevenueSeries, ScheduledRevenue
from .services import (
    MAX_GROSS_AMOUNT,
    calculate_fee,
    cancel_revenue,
    create_revenue,
    delete_revenue,
    payment_rate,
)

FIXED_GENERATION_MONTHS_AHEAD = 2
WEEKLY_GENERATION_WEEKS_AHEAD = 8
# Teto de geração sob demanda ao consultar meses futuros (a partir de hoje).
MAX_GENERATION_MONTHS_AHEAD = 24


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
    if amount > MAX_GROSS_AMOUNT or amount.as_tuple().exponent < -2:
        raise ValidationError('Informe um valor com até 10 dígitos inteiros e duas casas decimais.')
    return amount


def _validate_net_amount(amount, rate):
    if rate is not None and calculate_fee(amount, rate)[1] <= 0:
        raise ValidationError('O valor líquido da receita deve ser maior que zero.')


# --- Criação -----------------------------------------------------------

@transaction.atomic
def create_single_scheduled(business, user, description, amount, due_date):
    """Receita prevista avulsa (sem série)."""
    Business.objects.select_for_update().get(pk=business.pk)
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
                  day_of_month=None, weekday=None, total_installments=None,
                  method='', machine=None):
    """Cria a série e já gera as previsões iniciais."""
    Business.objects.select_for_update().get(pk=business.pk)
    amount = _to_amount(amount)
    rate = payment_rate(business, method, machine, amount) if method else None
    series = RevenueSeries(
        business=business,
        kind=kind,
        method=method,
        machine=machine,
        fee_rate=rate,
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
            method=series.method,
            machine=series.machine,
            fee_rate=series.fee_rate,
            description=f'{series.description} ({index}/{series.total_installments})',
            expected_amount=series.amount,
            due_date=due_date,
            installment_number=index,
            scheduled_date=due_date,
            created_by=user,
        )


# --- Geração sob demanda ----------------------------------------------

def _clamp_until(until):
    """Limita a data pedida ao teto de geração (hoje + MAX_GENERATION_MONTHS_AHEAD meses)."""
    if until is None:
        return None
    today = timezone.localdate()
    cap_month = _add_months(today.replace(day=1), MAX_GENERATION_MONTHS_AHEAD)
    cap = date(cap_month.year, cap_month.month, _last_day_of_month(cap_month.year, cap_month.month))
    return min(until, cap)


def _existing_dates(series):
    """Datas já ocupadas (qualquer situação), para nunca recriar previsões."""
    dates = set(series.occurrences.values_list('scheduled_date', flat=True))
    dates.discard(None)
    dates.update(series.occurrences.values_list('due_date', flat=True))
    return dates


@transaction.atomic
def generate_fixed_occurrences(series, user, start_date=None, until=None):
    Business.objects.select_for_update().get(pk=series.business_id)
    series = RevenueSeries.objects.select_for_update().get(pk=series.pk)
    if series.kind != RevenueSeries.KIND_FIXED or not series.is_active:
        return []

    today = timezone.localdate()
    first_allowed = start_date or today
    existing = _existing_dates(series)
    created = []

    limit = _clamp_until(until)
    month_cursor = first_allowed.replace(day=1)
    generated_months = 0
    while True:
        if generated_months >= FIXED_GENERATION_MONTHS_AHEAD + 1 and (
            limit is None or month_cursor > limit
        ):
            break
        generated_months += 1
        year, month = month_cursor.year, month_cursor.month
        day = min(series.day_of_month, _last_day_of_month(year, month))
        due_date = date(year, month, day)
        if due_date >= first_allowed and due_date not in existing:
            created.append(ScheduledRevenue.objects.create(
                business=series.business,
                series=series,
                method=series.method,
                machine=series.machine,
                fee_rate=series.fee_rate,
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
def generate_weekly_occurrences(series, user, start_date=None, until=None):
    Business.objects.select_for_update().get(pk=series.business_id)
    series = RevenueSeries.objects.select_for_update().get(pk=series.pk)
    if series.kind != RevenueSeries.KIND_WEEKLY or not series.is_active:
        return []

    today = timezone.localdate()
    first_allowed = start_date or today
    existing = _existing_dates(series)
    created = []

    days_ahead = (series.weekday - first_allowed.weekday()) % 7
    cursor = first_allowed + timedelta(days=days_ahead)
    limit = _clamp_until(until)
    generated_weeks = 0
    while generated_weeks < WEEKLY_GENERATION_WEEKS_AHEAD or (limit is not None and cursor <= limit):
        generated_weeks += 1
        if cursor not in existing:
            created.append(ScheduledRevenue.objects.create(
                business=series.business,
                series=series,
                method=series.method,
                machine=series.machine,
                fee_rate=series.fee_rate,
                description=series.description,
                expected_amount=series.amount,
                due_date=cursor,
                scheduled_date=cursor,
                created_by=user,
            ))
            existing.add(cursor)
        cursor += timedelta(days=7)
    return created


def ensure_series_occurrences(business, user, until=None):
    """
    Garante as previsões futuras de todas as séries fixas/semanais ativas.
    Com `until`, gera também até essa data (limitada a 24 meses a partir de hoje).
    """
    series_qs = RevenueSeries.objects.filter(
        business=business, is_active=True, deleted_at__isnull=True
    ).exclude(kind=RevenueSeries.KIND_INSTALLMENT)
    for series in series_qs:
        if series.kind == RevenueSeries.KIND_FIXED:
            generate_fixed_occurrences(series, user, until=until)
        elif series.kind == RevenueSeries.KIND_WEEKLY:
            generate_weekly_occurrences(series, user, until=until)


# --- Edição e cancelamento ---------------------------------------------

@transaction.atomic
def update_series_and_future_occurrences(series, description, amount):
    """
    Altera o molde e as previsões futuras ainda pendentes e não alteradas
    manualmente. Previsões recebidas, canceladas ou editadas à mão ficam intactas.
    """
    Business.objects.select_for_update().get(pk=series.business_id)
    series = RevenueSeries.objects.select_for_update().get(pk=series.pk)
    if series.kind == RevenueSeries.KIND_INSTALLMENT:
        raise ValidationError(
            'Séries parceladas não podem ter valor ou descrição alterados em massa.'
        )
    amount = _to_amount(amount)
    _validate_net_amount(amount, series.fee_rate)
    future = series.occurrences.filter(
        due_date__gte=timezone.localdate(),
        detached_from_series=False,
        status=ScheduledRevenue.STATUS_PENDING,
    )
    for rate in future.values_list('fee_rate', flat=True):
        _validate_net_amount(amount, rate)
    series.description = description
    series.amount = amount
    series.full_clean()
    series.save(update_fields=['description', 'amount', 'updated_at'])

    return future.update(description=description, expected_amount=amount)


@transaction.atomic
def cancel_future_occurrences(series, from_date=None):
    """
    Cancela as previsões pendentes a partir de `from_date` (padrão: hoje) e
    pausa a geração da série. Ocorrências anteriores a essa data, e as já
    recebidas, não são alteradas.
    """
    Business.objects.select_for_update().get(pk=series.business_id)
    series = RevenueSeries.objects.select_for_update().get(pk=series.pk)
    count = series.occurrences.filter(
        due_date__gte=from_date or timezone.localdate(),
        status=ScheduledRevenue.STATUS_PENDING,
        deleted_at__isnull=True,
    ).update(status=ScheduledRevenue.STATUS_CANCELLED)
    series.is_active = False
    series.save(update_fields=['is_active', 'updated_at'])
    return count


@transaction.atomic
def delete_series(series, user):
    """
    Exclui uma recorrência já cancelada (pausada) e apenas os lançamentos
    CANCELADOS dela. Previsões pendentes e receitas já recebidas permanecem.

    Nada é apagado fisicamente: a série e os lançamentos cancelados ficam
    marcados como excluídos (auditoria preservada) e saem das telas.
    """
    Business.objects.select_for_update().get(pk=series.business_id)
    series = RevenueSeries.objects.select_for_update().get(
        pk=series.pk, business_id=series.business_id
    )
    if series.deleted_at:
        raise ValidationError('Esta recorrência já foi excluída.')
    if series.is_active:
        raise ValidationError('Cancele a recorrência antes de excluí-la.')

    now = timezone.now()
    count = 0
    occurrence_ids = list(
        series.occurrences.filter(
            deleted_at__isnull=True, status=ScheduledRevenue.STATUS_CANCELLED
        ).values_list('pk', flat=True)
    )
    for pk in occurrence_ids:
        occurrence = ScheduledRevenue.objects.select_for_update().get(pk=pk)
        if occurrence.revenue_id:
            revenue = occurrence.revenue
            if revenue.is_cancelled and not revenue.deleted_at:
                delete_revenue(revenue, user)
        ScheduledRevenue.objects.filter(pk=pk, deleted_at__isnull=True).update(
            deleted_at=now, deleted_by=user, updated_at=now,
        )
        count += 1

    series.deleted_at = now
    series.deleted_by = user
    series.save(update_fields=['deleted_at', 'deleted_by', 'updated_at'])
    return count


def _lock_scheduled(scheduled):
    return ScheduledRevenue.objects.select_for_update().get(
        pk=scheduled.pk, business_id=scheduled.business_id
    )


@transaction.atomic
def set_scheduled_payment_details(scheduled, method, machine):
    """Completa uma previsão antiga sem confirmar o recebimento."""
    Business.objects.select_for_update().get(pk=scheduled.business_id)
    scheduled = _lock_scheduled(scheduled)
    if scheduled.status != ScheduledRevenue.STATUS_PENDING:
        raise ValidationError('Apenas receitas pendentes podem ser alteradas.')
    if scheduled.method:
        raise ValidationError('Esta previsão já tem forma de recebimento.')
    rate = payment_rate(scheduled.business, method, machine, scheduled.expected_amount)
    scheduled.method = method
    scheduled.machine = machine
    scheduled.fee_rate = rate
    scheduled.save(update_fields=['method', 'machine', 'fee_rate', 'updated_at'])
    return scheduled


@transaction.atomic
def update_scheduled(scheduled, description, amount, due_date):
    """Edita uma previsão pendente. Se divergir do molde, ela se desvincula da série."""
    Business.objects.select_for_update().get(pk=scheduled.business_id)
    scheduled = _lock_scheduled(scheduled)
    if scheduled.status != ScheduledRevenue.STATUS_PENDING:
        raise ValidationError('Apenas receitas previstas pendentes podem ser editadas.')
    amount = _to_amount(amount)
    _validate_net_amount(amount, scheduled.fee_rate)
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
    Business.objects.select_for_update().get(pk=scheduled.business_id)
    scheduled = _lock_scheduled(scheduled)
    if scheduled.status != ScheduledRevenue.STATUS_PENDING:
        raise ValidationError('Apenas receitas previstas pendentes podem ser canceladas.')
    scheduled.status = ScheduledRevenue.STATUS_CANCELLED
    scheduled.save(update_fields=['status', 'updated_at'])
    return scheduled


@transaction.atomic
def delete_scheduled(scheduled, user):
    """
    Exclui uma previsão sem liberar sua data para recriação. Uma previsão
    pendente é cancelada e excluída de uma vez; previsões recebidas devem
    ter o recebimento desfeito antes.
    """
    Business.objects.select_for_update().get(pk=scheduled.business_id)
    scheduled = _lock_scheduled(scheduled)
    if scheduled.deleted_at:
        raise ValidationError('Esta previsão já foi excluída.')
    if scheduled.status == ScheduledRevenue.STATUS_PENDING:
        scheduled.status = ScheduledRevenue.STATUS_CANCELLED
        scheduled.save(update_fields=['status', 'updated_at'])
    if scheduled.status != ScheduledRevenue.STATUS_CANCELLED:
        raise ValidationError('Desfaça o recebimento antes de excluir esta previsão.')
    now = timezone.now()
    if scheduled.revenue_id:
        from .services import delete_revenue
        delete_revenue(scheduled.revenue, user)
    scheduled.deleted_at = now
    scheduled.deleted_by = user
    scheduled.save(update_fields=['deleted_at', 'deleted_by', 'updated_at'])


@transaction.atomic
def receive_scheduled(scheduled, user, method, received_date=None, machine=None,
                      gross_amount=None):
    """
    Confirma o recebimento: cria a Revenue real (forma de recebimento e taxa
    da época, via `create_revenue`) e marca a previsão como recebida.
    """
    Business.objects.select_for_update().get(pk=scheduled.business_id)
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
    Business.objects.select_for_update().get(pk=scheduled.business_id)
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
