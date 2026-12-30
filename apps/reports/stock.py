"""Estoque: litros no tanque e engarrados, perdas, rendimento e cobertura."""

from decimal import Decimal

from django.db.models import Sum

from apps.inventory.models import BulkMovement, Product
from apps.inventory.services import bulk_balances, stock_balances

ZERO_L = Decimal('0.000')


def stock_summary(business, start, end, liters_sold, liters_bought, liters_per_day):
    """Situação atual do estoque e indicadores de eficiência do período."""
    tank = sum(bulk_balances(business).values(), ZERO_L)
    balances = stock_balances(business)
    bottled = ZERO_L
    bottles = Decimal('0')
    for product in Product.objects.filter(
        business=business, is_active=True, bulk_volume__isnull=False,
    ):
        units = balances.get(product.pk, Decimal('0'))
        if units > 0:
            bottles += units
            bottled += units * product.bulk_volume

    lost = BulkMovement.objects.filter(
        business=business, kind=BulkMovement.KIND_LOSS,
        created_at__date__gte=start, created_at__date__lte=end,
    ).aggregate(t=Sum('quantity'))['t'] or ZERO_L
    lost = abs(lost)

    total = tank + bottled
    coverage = None
    if liters_per_day and liters_per_day > 0:
        coverage = int(total / liters_per_day)
    yield_percent = None
    if liters_bought and liters_bought > 0:
        yield_percent = (liters_sold / liters_bought * 100).quantize(Decimal('0.1'))
    loss_percent = None
    if liters_bought and liters_bought > 0:
        loss_percent = (lost / liters_bought * 100).quantize(Decimal('0.1'))
    return {
        'tank': tank,
        'bottled': bottled,
        'bottles': bottles,
        'total': total,
        'lost': lost,
        'loss_percent': loss_percent,
        'yield_percent': yield_percent,
        'coverage_days': coverage,
    }
