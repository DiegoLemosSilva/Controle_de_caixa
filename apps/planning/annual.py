"""Resumo anual do planejamento, calculado a partir dos registros de origem."""

import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from apps.payables.models import PayablePayment
from apps.revenues.services import totals_by_day

from .models import FinancialPlan

ZERO = Decimal('0.00')
MONTH_NAMES = (
    'Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho',
    'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro',
)


def _net_revenue_by_month(business, year, today):
    """Receita líquida lançada por mês, apenas até hoje (dias futuros ficam de fora)."""
    last_day = min(date(year, 12, 31), today)
    revenue = defaultdict(lambda: ZERO)
    if last_day < date(year, 1, 1):
        return revenue
    for day, values in totals_by_day(business, date(year, 1, 1), last_day).items():
        revenue[day.month] += values['net']
    return revenue


def build_annual_summary(business, year, selected_month, today=None):
    """Retorna os 12 meses sem criar registros ou apresentar futuro como definitivo."""
    today = today or timezone.localdate()
    planned = defaultdict(lambda: ZERO)
    for row in (
        FinancialPlan.objects.filter(business=business, date__year=year)
        .values('date', 'indicator')
        .annotate(total=Sum('planned_amount'))
    ):
        planned[row['date'].month, row['indicator']] += row['total']

    expenses = defaultdict(lambda: ZERO)
    payments = (
        PayablePayment.objects.filter(payable__business=business, payable__due_date__year=year)
        .exclude(status=PayablePayment.STATUS_CANCELLED)
        .values('payable__due_date')
        .annotate(total=Sum('amount'))
    )
    for row in payments:
        expenses[row['payable__due_date'].month] += row['total']

    revenue = _net_revenue_by_month(business, year, today)

    months = []
    for month, name in enumerate(MONTH_NAMES, start=1):
        first = date(year, month, 1)
        last = date(year, month, calendar.monthrange(year, month)[1])
        if first > today:
            status = 'Futuro'
        elif last > today:
            status = 'Parcial'
        else:
            status = 'Concluído'

        revenue_planned = planned[month, FinancialPlan.INDICATOR_REVENUE]
        expenses_planned = planned[month, FinancialPlan.INDICATOR_PAID_EXPENSES]
        revenue_actual = revenue[month]
        expenses_actual = expenses[month]
        months.append({
            'month': month,
            'name': name,
            'selected': month == selected_month,
            'status': status,
            'revenue_planned': revenue_planned,
            'revenue_actual': revenue_actual,
            'expenses_planned': expenses_planned,
            'expenses_actual': expenses_actual,
            'net_planned': revenue_planned - expenses_planned,
            'net_actual': revenue_actual - expenses_actual,
        })
    return months


def build_annual_charts(months):
    """Prepara coordenadas SVG sem alterar os valores financeiros."""
    definitions = (
        ('Comparativo de receita líquida e gastos', 'Receita líquida realizada', 'Gastos realizados', 'revenue_actual', 'expenses_actual'),
        ('Receita líquida', 'Planejado', 'Realizado', 'revenue_planned', 'revenue_actual'),
        ('Gastos', 'Planejado', 'Realizado', 'expenses_planned', 'expenses_actual'),
        ('Resultado (Receita líquida − Gastos)', 'Planejado', 'Realizado', 'net_planned', 'net_actual'),
    )
    charts = []
    for title, label_a, label_b, field_a, field_b in definitions:
        values = []
        for month in months:
            for field in (field_a, field_b):
                if field in ('revenue_actual', 'net_actual') and month['status'] == 'Futuro':
                    continue
                values.append(month[field])
        has_nonzero_values = any(value != ZERO for value in values)
        low = min([ZERO] + values)
        high = max([ZERO] + values)
        if low == high:
            high = low + Decimal('1')
        span = high - low

        def coordinate(value):
            return Decimal('20') + (high - value) * Decimal('150') / span

        baseline = coordinate(ZERO)
        rows = []
        for index, month in enumerate(months):
            bars = []
            for series, field in enumerate((field_a, field_b)):
                pending = field in ('revenue_actual', 'net_actual') and month['status'] == 'Futuro'
                value = None if pending else month[field]
                y = baseline if pending else coordinate(value)
                bars.append({
                    'value': value,
                    'pending': pending,
                    'x': 56 + index * 50 + series * 15,
                    'y': f'{min(y, baseline):.2f}',
                    'height': f'{abs(baseline - y):.2f}',
                    'class_name': 'annual-chart__bar--first' if series == 0 else 'annual-chart__bar--second',
                    'label': label_a if series == 0 else label_b,
                })
            rows.append({
                'name': month['name'],
                'short_name': month['name'][:3],
                'status': month['status'],
                'x': 70 + index * 50,
                'bars': bars,
            })
        charts.append({
            'title': title, 'label_a': label_a, 'label_b': label_b,
            'high': high, 'low': low, 'baseline': f'{baseline:.2f}',
            'has_nonzero_values': has_nonzero_values,
            'rows': rows,
        })
    return charts
