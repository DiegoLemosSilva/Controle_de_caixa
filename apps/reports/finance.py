"""Recebimentos (Receitas) e contas a pagar do período."""

from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Sum
from django.utils import timezone

from apps.payables.models import Payable
from apps.revenues.services import (
    pending_revenue_totals,
    totals,
    totals_by_method,
)

ZERO = Decimal('0.00')
CENT = Decimal('0.01')


def receipts_summary(business, start, end):
    """Entradas recebidas (bruto, taxa, líquido), por forma, e valores ainda a receber."""
    received = totals(business, start, end)
    methods = totals_by_method(business, start, end)
    largest = max((m['gross'] for m in methods), default=ZERO)
    for row in methods:
        row['share'] = int(row['gross'] / largest * 100) if largest > 0 else 0
        row['percent'] = (
            (row['gross'] / received['gross'] * 100).quantize(Decimal('0.1'))
            if received['gross'] > 0 else Decimal('0.0')
        )
    average_fee = (
        (received['fee'] / received['gross'] * 100).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if received['gross'] > 0 else None
    )
    return {
        'gross': received['gross'],
        'fee': received['fee'],
        'net': received['net'],
        'average_fee_rate': average_fee,
        'methods': methods,
        'pending': pending_revenue_totals(business, start, end),
    }


def payables_summary(business, start, end):
    """Contas do período (pela data prevista): pagas, pendentes, vencidas e maiores fornecedores."""
    today = timezone.localdate()
    qs = Payable.objects.filter(
        business=business, due_date__gte=start, due_date__lte=end,
    ).exclude(status=Payable.STATUS_CANCELLED)
    paid = qs.filter(status=Payable.STATUS_PAID).aggregate(t=Sum('original_amount'))['t'] or ZERO
    open_qs = qs.exclude(status=Payable.STATUS_PAID)
    pending = open_qs.filter(due_date__gte=today).aggregate(t=Sum('original_amount'))['t'] or ZERO
    overdue_qs = open_qs.filter(due_date__lt=today)
    overdue = overdue_qs.aggregate(t=Sum('original_amount'))['t'] or ZERO

    suppliers = {}
    for payable in qs:
        name = payable.supplier_name or payable.description
        row = suppliers.setdefault(name, {'name': name, 'total': ZERO, 'count': 0})
        row['total'] += payable.original_amount
        row['count'] += 1
    top = sorted(suppliers.values(), key=lambda s: s['total'], reverse=True)[:5]
    total = paid + pending + overdue
    for row in top:
        row['share'] = int(row['total'] / total * 100) if total > 0 else 0
    return {
        'paid': paid,
        'pending': pending,
        'overdue': overdue,
        'overdue_count': overdue_qs.count(),
        'total': total,
        'paid_percent': int(paid / total * 100) if total > 0 else 0,
        'top_suppliers': top,
    }
