"""Vendas (comandas fechadas): faturamento, litros vendidos e lucro bruto."""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from apps.sales.models import Tab, TabItem

ZERO = Decimal('0.00')
ZERO_L = Decimal('0.000')
CENT = Decimal('0.01')
WEEKDAYS = [
    'Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo',
]


def _money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def closed_items(business, start, end):
    """Itens ativos de comandas fechadas no período (data do fechamento)."""
    return TabItem.objects.filter(
        tab__business=business,
        tab__status=Tab.STATUS_CLOSED,
        tab__closed_at__date__gte=start,
        tab__closed_at__date__lte=end,
        removed_at__isnull=True,
    ).select_related('tab', 'tab__customer')


def months_in_period(start, end):
    return (end.year - start.year) * 12 + end.month - start.month + 1


def sales_summary(business, start, end, average_cost=None):
    """
    Indicadores de venda do período. `average_cost` é o custo médio por litro
    (ou None quando não há compras com custo): sem ele, custo e lucro ficam None.
    """
    revenue = ZERO
    liters = ZERO_L
    items_without_volume = 0
    tabs = set()
    by_product = {}
    by_weekday = defaultdict(lambda: {'revenue': ZERO, 'liters': ZERO_L, 'tabs': set()})
    by_customer = {}

    for item in closed_items(business, start, end):
        subtotal = item.subtotal
        item_liters = ZERO_L
        if item.unit_volume:
            item_liters = (item.quantity * item.unit_volume).quantize(Decimal('0.001'))
        else:
            items_without_volume += 1
        tab = item.tab
        revenue += subtotal
        liters += item_liters
        tabs.add(tab.pk)

        product = by_product.setdefault(item.product_name, {
            'name': item.product_name, 'units': Decimal('0'), 'liters': ZERO_L,
            'revenue': ZERO,
        })
        product['units'] += item.quantity
        product['liters'] += item_liters
        product['revenue'] += subtotal

        day = by_weekday[tab.closed_at.astimezone().weekday()]
        day['revenue'] += subtotal
        day['liters'] += item_liters
        day['tabs'].add(tab.pk)

        name = tab.display_name or 'Sem identificação'
        customer = by_customer.setdefault(name, {
            'name': name, 'revenue': ZERO, 'liters': ZERO_L, 'tabs': set(),
        })
        customer['revenue'] += subtotal
        customer['liters'] += item_liters
        customer['tabs'].add(tab.pk)

    days = (end - start).days + 1
    months = months_in_period(start, end)
    tab_count = len(tabs)

    cogs = profit = margin = profit_per_liter = None
    if average_cost is not None:
        cogs = _money(liters * average_cost)
        profit = revenue - cogs
        margin = (profit / revenue * 100) if revenue > 0 else None
        if liters > 0:
            profit_per_liter = _money(profit / liters)

    products = sorted(by_product.values(), key=lambda p: p['revenue'], reverse=True)
    for product in products:
        product['share'] = int(product['revenue'] / revenue * 100) if revenue > 0 else 0
        product['cogs'] = (
            _money(product['liters'] * average_cost) if average_cost is not None else None
        )
        product['profit'] = (
            product['revenue'] - product['cogs'] if product['cogs'] is not None else None
        )

    weekdays = []
    best_revenue = max((d['revenue'] for d in by_weekday.values()), default=ZERO)
    for index, label in enumerate(WEEKDAYS):
        row = by_weekday.get(index)
        weekdays.append({
            'label': label,
            'revenue': row['revenue'] if row else ZERO,
            'liters': row['liters'] if row else ZERO_L,
            'tabs': len(row['tabs']) if row else 0,
            'share': int(row['revenue'] / best_revenue * 100) if row and best_revenue > 0 else 0,
        })

    customers = sorted(by_customer.values(), key=lambda c: c['revenue'], reverse=True)[:5]
    for customer in customers:
        customer['tabs'] = len(customer['tabs'])

    return {
        'revenue': revenue,
        'liters': liters,
        'tab_count': tab_count,
        'ticket': _money(revenue / tab_count) if tab_count else ZERO,
        'liters_per_tab': (liters / tab_count).quantize(Decimal('0.001')) if tab_count else ZERO_L,
        'liters_per_day': (liters / days).quantize(Decimal('0.001')),
        'liters_per_month': (liters / months).quantize(Decimal('0.001')),
        'price_per_liter': _money(revenue / liters) if liters > 0 else None,
        'cogs': cogs,
        'profit': profit,
        'margin': margin,
        'profit_per_liter': profit_per_liter,
        'items_without_volume': items_without_volume,
        'products': products,
        'weekdays': weekdays,
        'best_weekday': max(weekdays, key=lambda d: d['revenue']) if revenue > 0 else None,
        'customers': customers,
        'days': days,
        'months': months,
    }
