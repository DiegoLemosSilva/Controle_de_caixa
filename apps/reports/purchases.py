"""Compras de mercadoria (entradas no estoque bruto): investimento e custo médio."""

from decimal import Decimal

from apps.inventory.models import BulkMovement

ZERO = Decimal('0.00')
ZERO_L = Decimal('0.000')


def _entries(business):
    return BulkMovement.objects.filter(business=business, kind=BulkMovement.KIND_ENTRY)


def average_cost_per_liter(business, end):
    """
    Custo médio ponderado por litro (compra + frete) de todas as entradas com
    custo informado até a data final. Retorna None quando não há custo.
    """
    total = ZERO
    liters = ZERO_L
    for entry in _entries(business).filter(created_at__date__lte=end):
        cost = entry.total_cost
        if cost is None:
            continue
        total += cost
        liters += entry.quantity
    if liters <= 0 or total <= 0:
        return None
    return total / liters


def purchase_summary(business, start, end):
    """Investimento e litros comprados no período."""
    entries = list(_entries(business).filter(
        created_at__date__gte=start, created_at__date__lte=end,
    ))
    invested = ZERO
    purchase = ZERO
    freight = ZERO
    liters = ZERO_L
    without_cost = 0
    for entry in entries:
        liters += entry.quantity
        if entry.total_cost is None:
            without_cost += 1
            continue
        invested += entry.total_cost
        purchase += entry.purchase_amount or ZERO
        freight += entry.freight_amount or ZERO
    return {
        'invested': invested,
        'purchase': purchase,
        'freight': freight,
        'liters': liters,
        'count': len(entries),
        'without_cost': without_cost,
        'average_cost': average_cost_per_liter(business, end),
    }
