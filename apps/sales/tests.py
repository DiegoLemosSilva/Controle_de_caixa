from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.businesses.models import Business, BusinessOwner
from apps.businesses.services import OPERATOR_GROUP_NAME
from apps.customers.models import Customer
from apps.inventory.models import Product, StockMovement
from apps.inventory.services import register_entry, stock_of
from apps.receivables.models import Receivable
from apps.revenues.models import CardMachine, Revenue
from apps.revenues.services import (
    cancel_revenue,
    delete_revenue,
    totals,
    update_revenue,
)

from .models import Tab, TabItem, TabPayment
from .services import add_item, cancel_tab, close_tab, open_tab, remove_item

User = get_user_model()


class SalesBaseTestCase(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa A')
        self.other = Business.objects.create(name='Empresa B')
        self.user = User.objects.create_user(username='gerente', password='senha12345')
        self.other_user = User.objects.create_user(username='outro', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        BusinessOwner.objects.create(user=self.other_user, business=self.other)
        self.machine = CardMachine.objects.create(
            business=self.business, name='Stone',
            debit_rate=Decimal('1.50'), credit_rate=Decimal('3.50'),
        )
        self.other_machine = CardMachine.objects.create(
            business=self.other, name='Cielo',
            debit_rate=Decimal('2.00'), credit_rate=Decimal('4.00'),
        )
        self.beer = Product.objects.create(
            business=self.business, name='Cerveja', sale_price=Decimal('8.00'),
            cost_price=Decimal('4.00'),
        )
        self.cheese = Product.objects.create(
            business=self.business, name='Queijo', unit='kg', sale_price=Decimal('40.00'),
        )
        self.other_product = Product.objects.create(
            business=self.other, name='Cerveja', sale_price=Decimal('9.00'),
        )
        register_entry(self.business, self.user, self.beer, Decimal('20'))
        register_entry(self.business, self.user, self.cheese, Decimal('5'))
        self.today = timezone.localdate()
        self.customer = Customer.objects.create(business=self.business, name='Cliente Alfa')
        self.other_customer = Customer.objects.create(business=self.other, name='Cliente Beta')

    def month(self):
        return self.today.replace(day=1), self.today

    def tab_with_items(self):
        """Comanda com 2 cervejas (16,00) e 0,5 kg de queijo (20,00): total 36,00."""
        tab = open_tab(self.business, self.user, self.customer, 'Mesa 1')
        add_item(self.business, self.user, tab, self.beer, Decimal('2'))
        add_item(self.business, self.user, tab, self.cheese, Decimal('0.5'))
        return tab


class TabItemTests(SalesBaseTestCase):
    def test_tab_numbers_are_sequential_per_business(self):
        first = open_tab(self.business, self.user, self.customer)
        second = open_tab(self.business, self.user, self.customer)
        foreign = open_tab(self.other, self.other_user, self.other_customer)
        self.assertEqual((first.number, second.number, foreign.number), (1, 2, 1))

    def test_tab_requires_registered_active_customer_of_same_business(self):
        inactive = Customer.objects.create(
            business=self.business, name='Cliente Inativo', is_active=False,
        )
        for customer in (None, inactive, self.other_customer):
            with self.subTest(customer=customer), self.assertRaises(ValidationError):
                open_tab(self.business, self.user, customer)
        self.assertFalse(Tab.objects.exists())

    def test_tab_is_linked_to_customer_and_named_after_it(self):
        tab = open_tab(self.business, self.user, self.customer, 'Mesa 3')
        self.assertEqual(tab.customer, self.customer)
        self.assertEqual(tab.display_name, 'Cliente Alfa')
        self.assertEqual(str(tab), 'Comanda #1 - Cliente Alfa')

    def test_item_copies_price_and_discounts_stock_immediately(self):
        tab = open_tab(self.business, self.user, self.customer)
        item = add_item(self.business, self.user, tab, self.beer, Decimal('3'))
        self.assertEqual(item.unit_price, Decimal('8.00'))
        self.assertEqual(item.unit_cost, Decimal('4.00'))
        self.assertEqual(item.product_name, 'Cerveja')
        self.assertEqual(item.subtotal, Decimal('24.00'))
        self.assertEqual(stock_of(self.beer), Decimal('17'))
        self.assertEqual(item.movement.kind, StockMovement.KIND_SALE)

    def test_changing_product_does_not_change_old_items(self):
        tab = open_tab(self.business, self.user, self.customer)
        item = add_item(self.business, self.user, tab, self.beer, Decimal('1'))
        self.beer.sale_price = Decimal('50.00')
        self.beer.name = 'Outra'
        self.beer.save()
        item.refresh_from_db()
        self.assertEqual(item.unit_price, Decimal('8.00'))
        self.assertEqual(item.product_name, 'Cerveja')
        self.assertEqual(tab.total, Decimal('8.00'))

    def test_insufficient_stock_blocks_item(self):
        tab = open_tab(self.business, self.user, self.customer)
        with self.assertRaises(ValidationError) as ctx:
            add_item(self.business, self.user, tab, self.beer, Decimal('25'))
        self.assertIn('Estoque insuficiente', str(ctx.exception))
        self.assertIn('disponível 20', str(ctx.exception))
        self.assertEqual(stock_of(self.beer), Decimal('20'))
        self.assertFalse(TabItem.objects.exists())
        self.assertEqual(StockMovement.objects.filter(kind=StockMovement.KIND_SALE).count(), 0)

    def test_can_sell_exactly_the_available_stock(self):
        tab = open_tab(self.business, self.user, self.customer)
        add_item(self.business, self.user, tab, self.beer, Decimal('20'))
        self.assertEqual(stock_of(self.beer), Decimal('0'))
        with self.assertRaises(ValidationError):
            add_item(self.business, self.user, tab, self.beer, Decimal('1'))
        self.assertEqual(TabItem.objects.count(), 1)

    def test_product_without_stock_cannot_be_sold(self):
        empty = Product.objects.create(
            business=self.business, name='Vazio', sale_price=Decimal('5.00'),
        )
        tab = open_tab(self.business, self.user, self.customer)
        with self.assertRaises(ValidationError) as ctx:
            add_item(self.business, self.user, tab, empty, Decimal('1'))
        self.assertIn('disponível 0', str(ctx.exception))
        self.assertFalse(TabItem.objects.exists())

    def test_removing_item_makes_stock_available_again(self):
        tab = open_tab(self.business, self.user, self.customer)
        item = add_item(self.business, self.user, tab, self.beer, Decimal('20'))
        remove_item(self.business, self.user, item)
        add_item(self.business, self.user, tab, self.beer, Decimal('20'))
        self.assertEqual(stock_of(self.beer), Decimal('0'))

    def test_remove_item_reverses_stock_and_keeps_history(self):
        tab = open_tab(self.business, self.user, self.customer)
        item = add_item(self.business, self.user, tab, self.beer, Decimal('4'))
        remove_item(self.business, self.user, item)
        item.refresh_from_db()
        self.assertTrue(item.is_removed)
        self.assertEqual(item.reversal_movement.kind, StockMovement.KIND_REVERSAL)
        self.assertEqual(stock_of(self.beer), Decimal('20'))
        self.assertEqual(tab.total, Decimal('0.00'))
        with self.assertRaises(ValidationError):
            remove_item(self.business, self.user, item)
        self.assertEqual(stock_of(self.beer), Decimal('20'))

    def test_invalid_items_are_rejected(self):
        tab = open_tab(self.business, self.user, self.customer)
        for value in ('0', '-1', 'abc', 'NaN'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                add_item(self.business, self.user, tab, self.beer, value)
        with self.assertRaises(ValidationError):
            add_item(self.business, self.user, tab, self.beer, Decimal('1.5'))
        with self.assertRaises(ValidationError):
            add_item(self.business, self.user, tab, self.other_product, Decimal('1'))
        self.beer.is_active = False
        self.beer.save()
        with self.assertRaises(ValidationError):
            add_item(self.business, self.user, tab, self.beer, Decimal('1'))
        self.assertFalse(TabItem.objects.exists())

    def test_other_business_tab_is_rejected(self):
        foreign_tab = open_tab(self.other, self.other_user, self.other_customer)
        with self.assertRaises(ValidationError):
            add_item(self.business, self.user, foreign_tab, self.beer, Decimal('1'))
        self.assertEqual(stock_of(self.beer), Decimal('20'))

    def test_cannot_add_item_to_closed_tab(self):
        tab = self.tab_with_items()
        close_tab(self.business, self.user, tab, [{'method': 'pix', 'amount': '36.00'}])
        with self.assertRaises(ValidationError):
            add_item(self.business, self.user, tab, self.beer, Decimal('1'))


class CloseTabTests(SalesBaseTestCase):
    def test_close_with_split_payment_creates_one_revenue_per_payment(self):
        tab = self.tab_with_items()
        self.assertEqual(tab.total, Decimal('36.00'))
        close_tab(self.business, self.user, tab, [
            {'method': 'pix', 'amount': '16.00'},
            {'method': 'credito', 'amount': '20.00', 'machine': self.machine},
        ])
        tab.refresh_from_db()
        self.assertTrue(tab.is_closed)
        self.assertEqual(tab.closed_by, self.user)
        self.assertEqual(TabPayment.objects.filter(tab=tab).count(), 2)
        self.assertEqual(Revenue.objects.filter(business=self.business).count(), 2)
        credit = Revenue.objects.get(method='credito')
        self.assertEqual(credit.fee_rate, Decimal('3.50'))
        self.assertEqual(credit.fee_amount, Decimal('0.70'))
        self.assertEqual(credit.net_amount, Decimal('19.30'))
        self.assertEqual(credit.date, self.today)
        self.assertTrue(credit.is_received)
        result = totals(self.business, *self.month())
        self.assertEqual(result['gross'], Decimal('36.00'))
        self.assertEqual(result['net'], Decimal('35.30'))

    def test_payment_sum_must_equal_total(self):
        tab = self.tab_with_items()
        for payments in (
            [{'method': 'pix', 'amount': '35.99'}],
            [{'method': 'pix', 'amount': '36.01'}],
            [{'method': 'pix', 'amount': '10.00'}, {'method': 'dinheiro', 'amount': '10.00'}],
            [],
        ):
            with self.subTest(payments=payments), self.assertRaises(ValidationError):
                close_tab(self.business, self.user, tab, payments)
        tab.refresh_from_db()
        self.assertTrue(tab.is_open)
        self.assertFalse(Revenue.objects.exists())

    def test_failure_in_second_payment_rolls_back_everything(self):
        tab = self.tab_with_items()
        with self.assertRaises(ValidationError):
            close_tab(self.business, self.user, tab, [
                {'method': 'pix', 'amount': '16.00'},
                {'method': 'credito', 'amount': '20.00'},  # cartão sem maquininha
            ])
        tab.refresh_from_db()
        self.assertTrue(tab.is_open)
        self.assertFalse(Revenue.objects.exists())
        self.assertFalse(TabPayment.objects.exists())

    def test_machine_from_other_business_is_rejected(self):
        tab = self.tab_with_items()
        with self.assertRaises(ValidationError):
            close_tab(self.business, self.user, tab, [
                {'method': 'debito', 'amount': '36.00', 'machine': self.other_machine},
            ])
        self.assertFalse(Revenue.objects.exists())

    def test_cannot_close_empty_or_already_closed_tab(self):
        empty = open_tab(self.business, self.user, self.customer)
        with self.assertRaises(ValidationError):
            close_tab(self.business, self.user, empty, [{'method': 'pix', 'amount': '10.00'}])
        tab = self.tab_with_items()
        close_tab(self.business, self.user, tab, [{'method': 'pix', 'amount': '36.00'}])
        with self.assertRaises(ValidationError):
            close_tab(self.business, self.user, tab, [{'method': 'pix', 'amount': '36.00'}])
        self.assertEqual(Revenue.objects.count(), 1)

    def test_closing_does_not_create_fiado(self):
        tab = self.tab_with_items()
        close_tab(self.business, self.user, tab, [{'method': 'dinheiro', 'amount': '36.00'}])
        self.assertFalse(Receivable.objects.exists())

    def test_other_business_cannot_close_tab(self):
        tab = self.tab_with_items()
        with self.assertRaises(ValidationError):
            close_tab(self.other, self.other_user, tab, [{'method': 'pix', 'amount': '36.00'}])
        tab.refresh_from_db()
        self.assertTrue(tab.is_open)


class CancelTabTests(SalesBaseTestCase):
    def test_cancel_closed_tab_cancels_revenues_and_reverses_stock(self):
        tab = self.tab_with_items()
        close_tab(self.business, self.user, tab, [
            {'method': 'pix', 'amount': '16.00'},
            {'method': 'credito', 'amount': '20.00', 'machine': self.machine},
        ])
        self.assertEqual(stock_of(self.beer), Decimal('18'))
        self.assertEqual(stock_of(self.cheese), Decimal('4.5'))
        cancel_tab(self.business, self.user, tab)
        tab.refresh_from_db()
        self.assertTrue(tab.is_cancelled)
        self.assertEqual(tab.cancelled_by, self.user)
        self.assertEqual(stock_of(self.beer), Decimal('20'))
        self.assertEqual(stock_of(self.cheese), Decimal('5'))
        self.assertEqual(Revenue.objects.filter(status=Revenue.STATUS_CANCELLED).count(), 2)
        self.assertEqual(totals(self.business, *self.month())['net'], Decimal('0.00'))
        # Histórico preservado.
        self.assertEqual(Revenue.objects.count(), 2)
        self.assertEqual(TabPayment.objects.count(), 2)
        self.assertEqual(TabItem.objects.count(), 2)

    def test_cancel_open_tab_reverses_stock(self):
        tab = self.tab_with_items()
        cancel_tab(self.business, self.user, tab)
        self.assertEqual(stock_of(self.beer), Decimal('20'))
        self.assertEqual(stock_of(self.cheese), Decimal('5'))
        self.assertFalse(Revenue.objects.exists())

    def test_cancel_twice_is_rejected_without_double_reversal(self):
        tab = self.tab_with_items()
        close_tab(self.business, self.user, tab, [{'method': 'pix', 'amount': '36.00'}])
        cancel_tab(self.business, self.user, tab)
        with self.assertRaises(ValidationError):
            cancel_tab(self.business, self.user, tab)
        self.assertEqual(stock_of(self.beer), Decimal('20'))

    def test_other_business_cannot_cancel_tab(self):
        tab = self.tab_with_items()
        with self.assertRaises(ValidationError):
            cancel_tab(self.other, self.other_user, tab)
        tab.refresh_from_db()
        self.assertTrue(tab.is_open)
        self.assertEqual(stock_of(self.beer), Decimal('18'))


class TabRevenueProtectionTests(SalesBaseTestCase):
    def setUp(self):
        super().setUp()
        tab = self.tab_with_items()
        close_tab(self.business, self.user, tab, [{'method': 'pix', 'amount': '36.00'}])
        self.tab = tab
        self.revenue = Revenue.objects.get()
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')

    def test_services_block_direct_changes(self):
        with self.assertRaises(ValidationError):
            cancel_revenue(self.revenue, self.user)
        with self.assertRaises(ValidationError):
            delete_revenue(self.revenue, self.user)
        with self.assertRaises(ValidationError):
            update_revenue(self.revenue, self.today, 'pix', Decimal('1.00'))
        self.revenue.refresh_from_db()
        self.assertEqual(self.revenue.status, Revenue.STATUS_ACTIVE)
        self.assertEqual(self.revenue.gross_amount, Decimal('36.00'))
        self.assertIsNone(self.revenue.deleted_at)

    def test_views_block_direct_changes(self):
        self.client.post(reverse('revenues:revenue_cancel', args=[self.revenue.pk]))
        self.client.post(reverse('revenues:revenue_delete', args=[self.revenue.pk]))
        self.client.post(reverse('revenues:revenue_update', args=[self.revenue.pk]), {
            'date': self.today.isoformat(), 'method': 'pix', 'gross_amount': '1.00',
        })
        self.revenue.refresh_from_db()
        self.assertEqual(self.revenue.status, Revenue.STATUS_ACTIVE)
        self.assertEqual(self.revenue.gross_amount, Decimal('36.00'))
        self.assertIsNone(self.revenue.deleted_at)

    def test_revenue_list_links_to_tab_instead_of_edit_buttons(self):
        response = self.client.get(reverse('revenues:dashboard'), {
            'year': self.today.year, 'month': self.today.month,
        })
        self.assertContains(response, reverse('sales:tab_detail', args=[self.tab.pk]))
        self.assertNotContains(
            response, f'action="{reverse("revenues:revenue_delete", args=[self.revenue.pk])}"'
        )
        self.assertNotContains(
            response, f'action="{reverse("revenues:revenue_update", args=[self.revenue.pk])}"'
        )

    def test_cancelling_tab_is_the_way_to_correct_revenue(self):
        cancel_tab(self.business, self.user, self.tab)
        self.revenue.refresh_from_db()
        self.assertEqual(self.revenue.status, Revenue.STATUS_CANCELLED)


class TabViewTests(SalesBaseTestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')

    def test_requires_login(self):
        response = Client().get(reverse('sales:tab_list'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)

    def test_open_tab_requires_registered_customer_via_view(self):
        Customer.objects.create(business=self.business, name='Cliente Inativo', is_active=False)
        for data in (
            {},
            {'customer': ''},
            {'customer': 'Cliente Beta'},
            {'customer': 'Cliente Inativo'},
            {'customer': 'Nome Inexistente'},
        ):
            with self.subTest(data=data):
                response = self.client.post(reverse('sales:tab_open'), data)
                self.assertEqual(response.status_code, 200)
        self.assertFalse(Tab.objects.exists())

    def test_open_tab_search_by_name_is_case_insensitive(self):
        response = self.client.post(reverse('sales:tab_open'), {'customer': '  cliente   ALFA '})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Tab.objects.get().customer, self.customer)

    def test_list_has_searchable_text_box_without_note_field(self):
        response = self.client.get(reverse('sales:tab_list'))
        self.assertContains(response, 'list="tab-customers"')
        self.assertContains(response, '<option value="Cliente Alfa">')
        self.assertNotContains(response, 'Cliente Beta')
        self.assertNotContains(response, 'name="label"')

    def test_open_tab_and_add_item_via_views(self):
        response = self.client.post(
            reverse('sales:tab_open'), {'customer': 'Cliente Alfa'},
        )
        self.assertEqual(response.status_code, 302)
        tab = Tab.objects.get()
        self.assertEqual(tab.customer, self.customer)
        self.assertEqual(tab.business, self.business)
        self.assertEqual(tab.opened_by, self.user)
        url = reverse('sales:tab_detail', args=[tab.pk])
        response = self.client.post(url, {'product': self.beer.pk, 'quantity': '2'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(tab.total, Decimal('16.00'))
        self.assertEqual(stock_of(self.beer), Decimal('18'))

    def test_insufficient_stock_is_blocked_by_view(self):
        tab = open_tab(self.business, self.user, self.customer)
        response = self.client.post(
            reverse('sales:tab_detail', args=[tab.pk]),
            {'product': self.beer.pk, 'quantity': '30'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Estoque insuficiente')
        self.assertFalse(TabItem.objects.exists())
        self.assertEqual(stock_of(self.beer), Decimal('20'))

    def test_select_shows_stock_and_disables_products_without_stock(self):
        empty = Product.objects.create(
            business=self.business, name='Vazio', sale_price=Decimal('5.00'),
        )
        tab = open_tab(self.business, self.user, self.customer)
        response = self.client.get(reverse('sales:tab_detail', args=[tab.pk]))
        self.assertContains(response, 'Cerveja (20 em estoque)')
        self.assertContains(response, 'Vazio (sem estoque)')
        self.assertContains(response, f'value="{empty.pk}" disabled')
        self.assertNotContains(response, f'value="{self.beer.pk}" disabled')

    def test_product_from_other_business_is_rejected_by_view(self):
        tab = open_tab(self.business, self.user, self.customer)
        self.client.post(
            reverse('sales:tab_detail', args=[tab.pk]),
            {'product': self.other_product.pk, 'quantity': '1'},
        )
        self.assertFalse(TabItem.objects.exists())

    def test_close_via_view_with_split_payment(self):
        tab = self.tab_with_items()
        response = self.client.post(reverse('sales:tab_close', args=[tab.pk]), {
            'pay0-method': 'pix', 'pay0-amount': '16.00',
            'pay1-method': 'debito', 'pay1-machine': self.machine.pk, 'pay1-amount': '20.00',
            'pay2-method': 'dinheiro', 'pay2-amount': '',
        })
        self.assertEqual(response.status_code, 302)
        tab.refresh_from_db()
        self.assertTrue(tab.is_closed)
        self.assertEqual(Revenue.objects.count(), 2)

    def test_close_via_view_with_wrong_sum_keeps_tab_open(self):
        tab = self.tab_with_items()
        response = self.client.post(reverse('sales:tab_close', args=[tab.pk]), {
            'pay0-method': 'pix', 'pay0-amount': '10.00',
        })
        self.assertEqual(response.status_code, 200)
        tab.refresh_from_db()
        self.assertTrue(tab.is_open)
        self.assertFalse(Revenue.objects.exists())

    def test_cannot_access_other_business_tab(self):
        foreign = open_tab(self.other, self.other_user, self.other_customer)
        self.assertEqual(
            self.client.get(reverse('sales:tab_detail', args=[foreign.pk])).status_code, 404
        )
        for name in ('sales:tab_close', 'sales:tab_cancel'):
            self.assertEqual(
                self.client.post(reverse(name, args=[foreign.pk])).status_code, 404
            )
        foreign.refresh_from_db()
        self.assertTrue(foreign.is_open)

    def test_lists_show_only_own_tabs(self):
        open_tab(self.business, self.user, self.customer, 'Minha mesa')
        open_tab(self.other, self.other_user, self.other_customer, 'Mesa alheia')
        response = self.client.get(reverse('sales:tab_list'))
        self.assertContains(response, 'Cliente Alfa')
        self.assertNotContains(response, 'Cliente Beta')
        self.assertNotContains(response, 'Cliente Beta</option>')

    def test_csrf_is_enforced(self):
        client = Client(enforce_csrf_checks=True)
        client.login(username='gerente', password='senha12345')
        response = client.post(
            reverse('sales:tab_open'), {'customer': 'Cliente Alfa'},
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Tab.objects.exists())

    def test_remove_item_via_view(self):
        tab = open_tab(self.business, self.user, self.customer)
        item = add_item(self.business, self.user, tab, self.beer, Decimal('2'))
        response = self.client.post(reverse('sales:tab_remove_item', args=[tab.pk, item.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(stock_of(self.beer), Decimal('20'))

    def test_get_is_not_allowed_on_state_changing_views(self):
        tab = self.tab_with_items()
        for name in ('sales:tab_close', 'sales:tab_cancel', 'sales:tab_open'):
            args = [] if name == 'sales:tab_open' else [tab.pk]
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 405)


class OperatorPermissionTests(SalesBaseTestCase):
    def setUp(self):
        super().setUp()
        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')

    def test_operator_can_open_add_remove_and_close(self):
        self.assertEqual(self.client.get(reverse('sales:tab_list')).status_code, 200)
        self.client.post(
            reverse('sales:tab_open'), {'customer': 'Cliente Alfa'},
        )
        tab = Tab.objects.get()
        url = reverse('sales:tab_detail', args=[tab.pk])
        self.client.post(url, {'product': self.beer.pk, 'quantity': '1'})
        self.client.post(url, {'product': self.beer.pk, 'quantity': '2'})
        item = tab.items.first()
        self.client.post(reverse('sales:tab_remove_item', args=[tab.pk, item.pk]))
        self.assertEqual(tab.total, Decimal('16.00'))
        response = self.client.post(reverse('sales:tab_close', args=[tab.pk]), {
            'pay0-method': 'pix', 'pay0-amount': '16.00',
        })
        self.assertEqual(response.status_code, 302)
        tab.refresh_from_db()
        self.assertTrue(tab.is_closed)

    def test_operator_cannot_cancel_tab(self):
        tab = self.tab_with_items()
        response = self.client.post(reverse('sales:tab_cancel', args=[tab.pk]))
        self.assertEqual(response.status_code, 403)
        tab.refresh_from_db()
        self.assertTrue(tab.is_open)

    def test_operator_does_not_see_cancel_button(self):
        tab = self.tab_with_items()
        response = self.client.get(reverse('sales:tab_detail', args=[tab.pk]))
        self.assertNotContains(response, reverse('sales:tab_cancel', args=[tab.pk]))

    def test_operator_cannot_manage_products_or_stock(self):
        self.assertEqual(self.client.get(reverse('inventory:product_list')).status_code, 403)
        self.assertEqual(
            self.client.get(reverse('inventory:stock_movement', args=[self.beer.pk])).status_code,
            403,
        )
        entry = StockMovement.objects.filter(product=self.beer, kind='entry').first()
        self.assertEqual(self.client.post(
            reverse('inventory:stock_movement_undo', args=[entry.pk]),
        ).status_code, 403)
        self.assertEqual(stock_of(self.beer), Decimal('20'))
