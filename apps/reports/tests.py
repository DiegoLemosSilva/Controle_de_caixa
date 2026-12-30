from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.businesses.models import Business, BusinessOwner
from apps.businesses.services import OPERATOR_GROUP_NAME
from apps.customers.models import Customer
from apps.inventory.models import BulkStock, Product
from apps.inventory.services import bottle, register_bulk_entry, register_bulk_loss
from apps.sales.services import add_item, cancel_tab, close_tab, open_tab

from .report import build_report

User = get_user_model()


class ReportBase(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa A')
        self.other = Business.objects.create(name='Empresa B')
        self.user = User.objects.create_user(username='dono', password='senha12345')
        self.other_user = User.objects.create_user(username='outro', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        BusinessOwner.objects.create(user=self.other_user, business=self.other)
        self.tank = BulkStock.objects.create(business=self.business, name='Pinga')
        self.product = Product.objects.create(
            business=self.business, name='Garrafa 2L', sale_price=Decimal('40.00'),
            bulk_stock=self.tank, bulk_volume=Decimal('2.000'),
        )
        self.customer = Customer.objects.create(business=self.business, name='Cliente Alfa')
        self.today = timezone.localdate()

    def buy(self, liters='1000', purchase='4000.00', freight='250.00'):
        return register_bulk_entry(
            self.business, self.user, self.tank, Decimal(liters),
            purchase_amount=Decimal(purchase) if purchase is not None else None,
            freight_amount=Decimal(freight) if freight is not None else None,
        )

    def sell(self, units, pay='pix'):
        tab = open_tab(self.business, self.user, self.customer)
        item = add_item(self.business, self.user, tab, self.product, Decimal(units))
        close_tab(self.business, self.user, tab, [{'method': pay, 'amount': item.subtotal}])
        return tab

    def report(self):
        return build_report(self.business, self.today, self.today)


class PurchaseTests(ReportBase):
    def test_investment_and_average_cost(self):
        self.buy()
        data = self.report()
        self.assertEqual(data['purchases']['invested'], Decimal('4250.00'))
        self.assertEqual(data['purchases']['liters'], Decimal('1000'))
        self.assertEqual(data['purchases']['average_cost'], Decimal('4.25'))

    def test_average_cost_is_weighted(self):
        self.buy('100', '400.00', '0.00')   # 4,00/L
        self.buy('300', '1500.00', '0.00')  # 5,00/L
        self.assertEqual(self.report()['purchases']['average_cost'], Decimal('4.75'))

    def test_purchases_without_cost_are_flagged_and_ignored_in_cost(self):
        self.buy('100', '400.00', '0.00')
        self.buy('500', None, None)
        data = self.report()
        self.assertEqual(data['purchases']['without_cost'], 1)
        self.assertEqual(data['purchases']['average_cost'], Decimal('4.00'))
        self.assertTrue(any('sem valor' in w for w in data['warnings']))

    def test_no_cost_means_no_profit(self):
        self.buy('100', None, None)
        bottle(self.business, self.user, self.product, 5)
        self.sell(1)
        data = self.report()
        self.assertIsNone(data['sales']['profit'])
        self.assertIsNone(data['result'])


class SalesTests(ReportBase):
    def setUp(self):
        super().setUp()
        self.buy()
        bottle(self.business, self.user, self.product, 20)

    def test_liters_sold_average_and_profit(self):
        self.sell(3)   # 6 L, R$ 120
        self.sell(2)   # 4 L, R$ 80
        sales = self.report()['sales']
        self.assertEqual(sales['revenue'], Decimal('200.00'))
        self.assertEqual(sales['liters'], Decimal('10.000'))
        self.assertEqual(sales['tab_count'], 2)
        self.assertEqual(sales['ticket'], Decimal('100.00'))
        self.assertEqual(sales['liters_per_tab'], Decimal('5.000'))
        self.assertEqual(sales['liters_per_day'], Decimal('10.000'))
        self.assertEqual(sales['cogs'], Decimal('42.50'))
        self.assertEqual(sales['profit'], Decimal('157.50'))
        self.assertEqual(sales['price_per_liter'], Decimal('20.00'))
        self.assertEqual(sales['profit_per_liter'], Decimal('15.75'))

    def test_cancelled_and_open_tabs_do_not_count(self):
        cancelled = self.sell(2)
        cancel_tab(self.business, self.user, cancelled)
        open_tab_ = open_tab(self.business, self.user, self.customer)
        add_item(self.business, self.user, open_tab_, self.product, Decimal('1'))
        sales = self.report()['sales']
        self.assertEqual(sales['tab_count'], 0)
        self.assertEqual(sales['liters'], Decimal('0.000'))

    def test_changing_product_volume_does_not_change_past_sales(self):
        self.sell(3)
        self.product.bulk_volume = Decimal('1.000')
        self.product.save()
        self.assertEqual(self.report()['sales']['liters'], Decimal('6.000'))

    def test_ranking_and_best_customer(self):
        self.sell(3)
        sales = self.report()['sales']
        self.assertEqual(sales['products'][0]['name'], 'Garrafa 2L')
        self.assertEqual(sales['customers'][0]['name'], 'Cliente Alfa')
        self.assertIsNotNone(sales['best_weekday'])

    def test_result_and_loss(self):
        self.sell(3)
        register_bulk_loss(self.business, self.user, self.tank, Decimal('10'))
        data = self.report()
        self.assertEqual(data['stock']['lost'], Decimal('10'))
        self.assertEqual(data['result'], Decimal('120.00') - Decimal('25.50'))

    def test_report_has_no_fiado_data(self):
        self.sell(1)
        self.assertNotIn('receivables', self.report())

    def test_isolated_between_businesses(self):
        self.sell(3)
        other = build_report(self.other, self.today, self.today)
        self.assertEqual(other['sales']['revenue'], Decimal('0.00'))
        self.assertEqual(other['purchases']['invested'], Decimal('0.00'))
        self.assertFalse(other['has_data'])


class ReportViewTests(ReportBase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username='dono', password='senha12345')

    def test_requires_login(self):
        response = Client().get(reverse('reports:report'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)

    def test_owner_sees_report(self):
        self.buy()
        response = self.client.get(reverse('reports:report'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Investimento total')
        self.assertContains(response, 'Custo médio por litro')
        self.assertContains(response, 'Litros vendidos')

    def test_coverage_formula_is_explained(self):
        self.buy()
        bottle(self.business, self.user, self.product, 20)
        self.sell(3)
        response = self.client.get(reverse('reports:report'))
        self.assertContains(response, 'Como a cobertura é calculada')
        self.assertContains(response, 'total em estoque ÷ média de litros vendidos por dia')
        stock = response.context['report']['stock']
        self.assertIsNotNone(stock['coverage_days'])
        self.assertContains(response, f"= cerca de {stock['coverage_days']} dia(s)")

    def test_operator_is_denied(self):
        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        self.assertEqual(self.client.get(reverse('reports:report')).status_code, 403)

    def test_invalid_period_shows_error_without_report(self):
        response = self.client.get(reverse('reports:report'), {
            'start': '2026-12-31', 'end': '2026-01-01',
        })
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('report', response.context)
        self.assertContains(response, 'posterior')

    def test_menu_has_report_link_for_owner_only(self):
        response = self.client.get(reverse('reports:report'))
        self.assertContains(response, f'href="{reverse("reports:report")}"')
        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        response = self.client.get(reverse('revenues:dashboard'))
        self.assertNotContains(response, f'href="{reverse("reports:report")}"')
