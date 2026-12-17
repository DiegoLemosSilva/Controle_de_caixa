"""Projeção mensal baseada em datas equivalentes do histórico."""

import calendar
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Min, Sum
from django.utils import timezone

from apps.payables.models import Payable
from apps.revenues.services import active_revenues

ZERO = Decimal('0.00')
CENT = Decimal('0.01')
WEEKDAYS = ('segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira',
            'sexta-feira', 'sábado', 'domingo')


def build_projection(business, year, month, today=None):
    """Calcula até três amostras por dia, sem usar o mês projetado."""
    today = today or timezone.localdate()
    start = date(year, month, 1)
    cutoff = min(start, today) - timedelta(days=1)
    revenues = active_revenues(business).filter(date__lte=cutoff)
    paid = Payable.objects.filter(
        business=business, status=Payable.STATUS_PAID, due_date__lte=cutoff
    )
    first_revenue = revenues.aggregate(first=Min('date'))['first']
    first_payment = paid.aggregate(first=Min('due_date'))['first']
    first = min((d for d in (first_revenue, first_payment) if d is not None), default=None)
    revenue_by_day = {
        row['date']: row['total']
        for row in revenues.values('date').annotate(total=Sum('net_amount'))
    }
    expense_by_day = {
        row['due_date']: row['total']
        for row in paid.values('due_date').annotate(total=Sum('original_amount'))
    }

    days = []
    for day in range(1, calendar.monthrange(year, month)[1] + 1):
        target = date(year, month, day)
        samples = []
        y, m = cutoff.year, cutoff.month
        while first and (y, m) >= (first.year, first.month) and len(samples) < 3:
            if day <= calendar.monthrange(y, m)[1]:
                candidate = date(y, m, day)
                if first <= candidate <= cutoff and candidate.weekday() == target.weekday():
                    samples.append({
                        'date': candidate,
                        'revenue': revenue_by_day.get(candidate, ZERO),
                        'expense': expense_by_day.get(candidate, ZERO),
                    })
            if m == 1:
                y, m = y - 1, 12
            else:
                m -= 1
        if samples:
            n = Decimal(len(samples))
            revenue = (sum((s['revenue'] for s in samples), ZERO) / n).quantize(CENT, rounding=ROUND_HALF_UP)
            expense = (sum((s['expense'] for s in samples), ZERO) / n).quantize(CENT, rounding=ROUND_HALF_UP)
        else:
            revenue = expense = ZERO
        days.append({'date': target, 'samples': samples, 'revenue': revenue, 'expense': expense})

    return {'days': days, 'first': first, 'cutoff': cutoff}


def build_projection_context(business, year, month):
    projection = build_projection(business, year, month)
    days = projection['days']
    lines = [
        f'Projeção para {month:02d}/{year}.',
        'Método: média simples das até três datas anteriores ao mês projetado, já encerradas, '
        'com mesmo dia do mês e dia da semana. Valores arredondados em centavos.',
        'Receita: líquida, sem receitas canceladas. Gastos: contas pagas, pela data de vencimento.',
        'Dias sem lançamentos dentro do histórico disponível contam como zero; '
        'isso pode distorcer a estimativa se o cadastro estiver incompleto.',
        'Estimativas não são valores realizados nem garantia de resultados.',
    ]
    if projection['first']:
        lines.append(f'Início dos registros financeiros ativos: {projection["first"]:%d/%m/%Y}.')
    else:
        lines.append('Não há histórico financeiro anterior disponível.')
    lines.append('')
    missing = 0
    for row in days:
        target = row['date']
        lines.append(f'{target:%d/%m/%Y} ({WEEKDAYS[target.weekday()]}):')
        if not row['samples']:
            missing += 1
            lines.append('  Sem datas correspondentes no histórico; projeção indisponível.')
            continue
        for sample in row['samples']:
            lines.append(
                f'  Histórico {sample["date"]:%d/%m/%Y}: '
                f'receita líquida R$ {sample["revenue"]:.2f}; gastos pagos R$ {sample["expense"]:.2f}.'
            )
        lines.append(
            f'  Média estimada ({len(row["samples"])}/3 datas): '
            f'receita R$ {row["revenue"]:.2f}; gastos R$ {row["expense"]:.2f}; '
            f'diferença R$ {row["revenue"] - row["expense"]:.2f}.'
        )
        if len(row['samples']) < 3:
            lines.append('  Atenção: histórico insuficiente para três comparações; estimativa limitada.')
    projected = [row for row in days if row['samples']]
    revenue_total = sum((row['revenue'] for row in projected), ZERO)
    expense_total = sum((row['expense'] for row in projected), ZERO)
    if projected:
        label = 'parcial' if missing else 'estimado'
        lines.append(
            f'\nTotal {label} ({len(projected)}/{len(days)} dias): receita R$ {revenue_total:.2f}; '
            f'gastos R$ {expense_total:.2f}; diferença R$ {revenue_total - expense_total:.2f}.'
        )
    else:
        lines.append('\nTotal mensal indisponível por falta de histórico.')
    if missing:
        lines.append(f'{missing} dia(s) sem estimativa não foram incluídos no total; não trate o total parcial como mensal.')
    return '\n'.join(lines)
