import json
import re
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.businesses.models import Business, BusinessOwner
from apps.payables.models import Payable, PayablePayment
from apps.revenues.models import CardMachine
from apps.revenues.services import cancel_revenue, create_revenue

from .annual import build_annual_charts, build_annual_summary
from .models import FinancialPlan


class AnnualSummaryTests(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa A')
        self.other = Business.objects.create(name='Empresa B')
        self.user = get_user_model().objects.create_user(username='gerente', password='senha123')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.today = timezone.localdate()

    def _plan(self, business, indicator, day, amount):
        FinancialPlan.objects.create(
            business=business, indicator=indicator, date=day, planned_amount=Decimal(amount)
        )

    def _payment(self, business, due_date, amount, status=PayablePayment.STATUS_ACTIVE):
        payable = Payable.objects.create(
            business=business, description='Conta', original_amount=Decimal(amount),
            due_date=due_date, created_by=self.user,
        )
        return PayablePayment.objects.create(
            payable=payable, amount=Decimal(amount), paid_at=timezone.now(),
            paid_by=self.user, status=status,
        )

    def test_twelve_months_plans_and_payments_are_isolated(self):
        self._plan(self.business, FinancialPlan.INDICATOR_REVENUE, date(2024, 2, 29), '100.00')
        self._plan(self.business, FinancialPlan.INDICATOR_PAID_EXPENSES, date(2024, 2, 29), '30.00')
        self._plan(self.other, FinancialPlan.INDICATOR_REVENUE, date(2024, 2, 29), '999.00')
        self._payment(self.business, date(2024, 2, 29), '20.00')
        self._payment(self.business, date(2024, 2, 29), '10.00', PayablePayment.STATUS_CANCELLED)
        self._payment(self.other, date(2024, 2, 29), '999.00')

        with self.assertNumQueries(3):
            months = build_annual_summary(self.business, 2024, 2, today=date(2024, 2, 15))
        self.assertEqual(len(months), 12)
        february = months[1]
        self.assertTrue(february['selected'])
        self.assertEqual(february['revenue_planned'], Decimal('100.00'))
        self.assertEqual(february['expenses_planned'], Decimal('30.00'))
        self.assertEqual(february['expenses_actual'], Decimal('20.00'))
        self.assertEqual(february['net_planned'], Decimal('70.00'))
        self.assertEqual(february['status'], 'Parcial')
        self.assertEqual(months[0]['status'], 'Concluído')
        self.assertEqual(months[2]['status'], 'Futuro')

    def test_revenue_actual_is_net_of_fees_and_ignores_cancelled_future_and_other_business(self):
        machine = CardMachine.objects.create(
            business=self.business, name='Stone',
            debit_rate=Decimal('1.50'), credit_rate=Decimal('3.50'),
        )
        create_revenue(self.business, self.user, date(2024, 6, 10), 'pix', Decimal('50.00'))
        create_revenue(
            self.business, self.user, date(2024, 6, 12), 'credito', Decimal('100.00'),
            machine=machine,
        )
        cancelled = create_revenue(
            self.business, self.user, date(2024, 6, 11), 'dinheiro', Decimal('999.00')
        )
        cancel_revenue(cancelled, self.user)
        create_revenue(self.business, self.user, date(2024, 6, 20), 'pix', Decimal('500.00'))
        create_revenue(self.other, self.user, date(2024, 6, 10), 'pix', Decimal('777.00'))

        months = build_annual_summary(self.business, 2024, 6, today=date(2024, 6, 15))

        # 50,00 + 96,50 (100,00 menos 3,5%); a receita do dia 20 é futura.
        self.assertEqual(months[5]['revenue_actual'], Decimal('146.50'))
        self.assertEqual(months[4]['revenue_actual'], Decimal('0.00'))

    def test_dashboard_shows_annual_summary_when_selected(self):
        self.client.force_login(self.user)
        response = self.client.get(
            reverse('planning:plan_dashboard'),
            {'year': self.today.year, 'month': self.today.month, 'view': 'annual'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Visão anual')
        self.assertContains(response, 'annual-chart__graphic', count=4)
        self.assertContains(response, 'data-orientation="vertical"', count=1)
        self.assertContains(response, 'data-orientation="horizontal"', count=3)
        self.assertContains(response, 'class="annual-chart__accessible-table"', count=4)
        self.assertContains(response, 'css/planning/annual.css')
        self.assertContains(response, 'js/vendor/echarts/echarts.min.js')
        self.assertContains(response, 'js/planning/annual_charts.js')
        match = re.search(
            r'<script id="annual-charts-data" type="application/json">(.*?)</script>',
            response.content.decode(), re.DOTALL,
        )
        self.assertIsNotNone(match)
        serialized = json.loads(match.group(1))
        self.assertEqual(len(serialized), 4)
        charts = response.context['annual_charts']
        self.assertEqual(charts[0]['title'], 'Comparativo de receita líquida e gastos')
        self.assertEqual(len(charts[0]['rows']), 12)
        current = response.context['annual_summary'][self.today.month - 1]
        self.assertEqual(current['revenue_planned'], response.context['revenue_summary']['total_planned'])
        self.assertEqual(current['revenue_actual'], response.context['revenue_summary']['total_actual'])
        self.assertEqual(current['expenses_actual'], response.context['expenses_summary']['total_actual'])

    def test_other_views_do_not_load_chart_library(self):
        self.client.force_login(self.user)
        for view in ('daily', 'weekly'):
            with self.subTest(view=view):
                response = self.client.get(reverse('planning:plan_dashboard'), {'view': view})
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, 'js/vendor/echarts/echarts.min.js')
                self.assertNotContains(response, 'js/planning/annual_charts.js')

    def test_charts_handle_pending_partial_and_negative_values(self):
        months = [{
            'name': 'Janeiro',
            'status': 'Parcial',
            'revenue_actual': Decimal('60.00'),
            'expenses_actual': Decimal('80.00'),
            'revenue_planned': Decimal('100.00'),
            'expenses_planned': Decimal('40.00'),
            'net_actual': Decimal('-20.00'),
            'net_planned': Decimal('60.00'),
        }, {
            'name': 'Fevereiro',
            'status': 'Futuro',
            'revenue_actual': Decimal('0.00'),
            'expenses_actual': Decimal('15.00'),
            'revenue_planned': Decimal('0.00'),
            'expenses_planned': Decimal('0.00'),
            'net_actual': Decimal('-15.00'),
            'net_planned': Decimal('0.00'),
        }]
        comparison, _, _, net = build_annual_charts(months)
        self.assertEqual(comparison['rows'][0]['bars'][0]['value'], Decimal('60.00'))
        self.assertTrue(comparison['rows'][1]['bars'][0]['pending'])
        self.assertEqual(comparison['rows'][1]['bars'][1]['value'], Decimal('15.00'))
        self.assertEqual(net['rows'][0]['bars'][1]['value'], Decimal('-20.00'))
        self.assertEqual(net['rows'][0]['bars'][1]['y'], net['baseline'])
        self.assertGreater(Decimal(net['rows'][0]['bars'][1]['height']), 0)
        self.assertTrue(net['rows'][1]['bars'][1]['pending'])
