"""Monta o relatório completo do período a partir dos módulos de cálculo."""

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from .finance import payables_summary, receipts_summary
from .purchases import purchase_summary
from .sales import sales_summary
from .stock import stock_summary

ZERO = Decimal('0.00')
CENT = Decimal('0.01')


def _variation(current, previous):
    """Variação percentual contra o período anterior (None sem base de comparação)."""
    if current is None or previous is None or previous == 0:
        return None
    return ((current - previous) / abs(previous) * 100).quantize(Decimal('0.1'))


def _compare(current, previous):
    return {
        'previous': previous,
        'variation': _variation(current, previous),
    }


def build_report(business, start, end):
    purchases = purchase_summary(business, start, end)
    average_cost = purchases['average_cost']
    sales = sales_summary(business, start, end, average_cost)
    receipts = receipts_summary(business, start, end)
    payables = payables_summary(business, start, end)
    stock = stock_summary(
        business, start, end,
        liters_sold=sales['liters'],
        liters_bought=purchases['liters'],
        liters_per_day=sales['liters_per_day'],
    )

    # Resultado do período: receita líquida recebida − custo da mercadoria
    # vendida − contas pagas. Sem custo médio, o resultado não é calculado.
    result = None
    if sales['cogs'] is not None:
        result = receipts['net'] - sales['cogs'] - payables['paid']

    # Ponto de equilíbrio: litros por mês para cobrir as contas pagas,
    # dado o lucro por litro (preço médio − custo médio).
    break_even = None
    profit_per_liter = sales['profit_per_liter']
    if profit_per_liter is not None and profit_per_liter > 0:
        monthly_costs = payables['paid'] / sales['months']
        break_even = (monthly_costs / profit_per_liter).quantize(
            Decimal('0.1'), rounding=ROUND_HALF_UP
        )

    # Período anterior, com a mesma duração, para comparação.
    length = (end - start).days + 1
    previous_end = start - timedelta(days=1)
    previous_start = previous_end - timedelta(days=length - 1)
    previous_sales = sales_summary(
        business, previous_start, previous_end, average_cost
    )
    previous_receipts = receipts_summary(business, previous_start, previous_end)
    comparison = {
        'start': previous_start,
        'end': previous_end,
        'revenue': _compare(sales['revenue'], previous_sales['revenue']),
        'liters': _compare(sales['liters'], previous_sales['liters']),
        'ticket': _compare(sales['ticket'], previous_sales['ticket']),
        'net_receipts': _compare(receipts['net'], previous_receipts['net']),
        'has_base': previous_sales['revenue'] > 0 or previous_receipts['net'] > 0,
    }

    warnings = []
    if purchases['without_cost']:
        warnings.append(
            f"{purchases['without_cost']} compra(s) sem valor informado: "
            'o custo médio considera só as compras com custo.'
        )
    if average_cost is None:
        warnings.append(
            'Não há compras com custo informado: custo, lucro e resultado não foram calculados.'
        )
    if sales['items_without_volume']:
        warnings.append(
            f"{sales['items_without_volume']} item(ns) vendido(s) sem volume: "
            'não entram nos litros.'
        )
    if sales['revenue'] != receipts['gross']:
        warnings.append(
            'Vendas (comandas) e recebimentos (Receitas) diferem no período: '
            'receitas lançadas à mão, a receber ou de outras datas explicam a diferença.'
        )

    return {
        'start': start,
        'end': end,
        'purchases': purchases,
        'sales': sales,
        'receipts': receipts,
        'payables': payables,
        'stock': stock,
        'result': result,
        'break_even': break_even,
        'comparison': comparison,
        'warnings': warnings,
        'has_data': bool(
            sales['tab_count'] or purchases['count'] or receipts['gross'] or payables['total']
        ),
    }
