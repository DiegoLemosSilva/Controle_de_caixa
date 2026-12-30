from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse

from apps.businesses.models import Business, BusinessOwner
from apps.businesses.services import OPERATOR_GROUP_NAME

from .models import Bottling, BulkMovement, BulkStock, Product, StockMovement
from .services import (
    bottle,
    bulk_balance,
    register_bulk_adjustment,
    register_bulk_entry,
    record_bulk_movement,
    register_bulk_loss,
    register_bulk_purchase,
    register_entry,
    stock_of,
    to_liters,
    undo_bottling,
)

User = get_user_model()


class BulkBaseTestCase(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa A')
        self.other = Business.objects.create(name='Empresa B')
        self.user = User.objects.create_user(username='gerente', password='senha12345')
        self.other_user = User.objects.create_user(username='outro', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        BusinessOwner.objects.create(user=self.other_user, business=self.other)
        self.tank = BulkStock.objects.create(business=self.business, name='Cachaça')
        self.other_tank = BulkStock.objects.create(business=self.other, name='Cachaça')
        self.bottle2 = Product.objects.create(
            business=self.business, name='Garrafa 2L', sale_price=Decimal('40.00'),
            bulk_stock=self.tank, bulk_volume=Decimal('2.000'),
        )
        self.bottle500 = Product.objects.create(
            business=self.business, name='Garrafa 500mL', sale_price=Decimal('12.00'),
            bulk_stock=self.tank, bulk_volume=Decimal('0.500'),
        )
        self.beer = Product.objects.create(
            business=self.business, name='Cerveja', sale_price=Decimal('8.00'),
        )
        register_bulk_entry(self.business, self.user, self.tank, Decimal('5000'))


class BulkMovementTests(BulkBaseTestCase):
    def test_balance_is_sum_of_movements(self):
        register_bulk_loss(self.business, self.user, self.tank, Decimal('100'))
        register_bulk_adjustment(self.business, self.user, self.tank, Decimal('-50'), 'Contagem')
        register_bulk_adjustment(self.business, self.user, self.tank, Decimal('10'), 'Contagem')
        self.assertEqual(bulk_balance(self.tank), Decimal('4860'))
        self.assertEqual(self.tank.balance, Decimal('4860'))

    def test_tank_never_goes_negative(self):
        with self.assertRaises(ValidationError):
            register_bulk_loss(self.business, self.user, self.tank, Decimal('5000.001'))
        with self.assertRaises(ValidationError):
            register_bulk_adjustment(self.business, self.user, self.tank, Decimal('-6000'), 'x')
        self.assertEqual(bulk_balance(self.tank), Decimal('5000'))

    def test_invalid_values_and_missing_reason(self):
        for value in ('0', '-1', 'abc', 'NaN'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                register_bulk_entry(self.business, self.user, self.tank, value)
        with self.assertRaises(ValidationError):
            register_bulk_adjustment(self.business, self.user, self.tank, Decimal('1'), ' ')

    def test_other_business_tank_is_rejected(self):
        with self.assertRaises(ValidationError):
            register_bulk_entry(self.business, self.user, self.other_tank, Decimal('10'))
        self.assertEqual(bulk_balance(self.other_tank), Decimal('0'))

    def test_movements_are_immutable(self):
        movement = BulkMovement.objects.get()
        movement.quantity = Decimal('1')
        with self.assertRaises(ValidationError):
            movement.save()
        with self.assertRaises(ValidationError):
            movement.delete()

    def test_duplicate_tank_name_per_business(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            BulkStock.objects.create(business=self.business, name='Cachaça')

    def test_ml_and_l_conversion(self):
        self.assertEqual(to_liters('500', 'ml'), Decimal('0.500'))
        self.assertEqual(to_liters('1500', 'ml'), Decimal('1.500'))
        self.assertEqual(to_liters('2', 'l'), Decimal('2.000'))
        self.assertEqual(to_liters('0.75', 'l'), Decimal('0.750'))
        for value, unit in (('0', 'l'), ('-1', 'ml'), ('abc', 'l'), ('0.4', 'ml'), ('1', 'gal')):
            with self.subTest(value=value, unit=unit), self.assertRaises(ValidationError):
                to_liters(value, unit)


class BulkPurchaseCostTests(BulkBaseTestCase):
    def test_entry_stores_purchase_and_freight(self):
        movement = register_bulk_entry(
            self.business, self.user, self.tank, Decimal('1000'),
            purchase_amount=Decimal('4000.00'), freight_amount=Decimal('250.50'),
        )
        movement.refresh_from_db()
        self.assertEqual(movement.purchase_amount, Decimal('4000.00'))
        self.assertEqual(movement.freight_amount, Decimal('250.50'))
        self.assertEqual(movement.total_cost, Decimal('4250.50'))
        self.assertEqual(movement.cost_per_liter, Decimal('4.25'))

    def test_cost_is_optional_and_partial_values_work(self):
        plain = BulkMovement.objects.get()
        self.assertIsNone(plain.total_cost)
        self.assertIsNone(plain.cost_per_liter)
        only_freight = register_bulk_entry(
            self.business, self.user, self.tank, Decimal('100'),
            freight_amount=Decimal('50.00'),
        )
        self.assertEqual(only_freight.total_cost, Decimal('50.00'))
        self.assertEqual(only_freight.cost_per_liter, Decimal('0.50'))

    def test_invalid_amounts_are_rejected(self):
        for kwargs in (
            {'purchase_amount': Decimal('-1')},
            {'freight_amount': Decimal('-0.01')},
            {'purchase_amount': 'abc'},
            {'freight_amount': 'NaN'},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValidationError):
                register_bulk_entry(self.business, self.user, self.tank, Decimal('10'), **kwargs)
        self.assertEqual(bulk_balance(self.tank), Decimal('5000'))

    def test_cost_only_allowed_on_entries(self):
        with self.assertRaises(ValidationError):
            record_bulk_movement(
                self.business, self.user, self.tank, BulkMovement.KIND_LOSS,
                Decimal('-10'), purchase_amount=Decimal('5.00'),
            )
        self.assertEqual(bulk_balance(self.tank), Decimal('5000'))

    def test_cost_is_saved_via_view_and_shown_in_history(self):
        client = Client()
        client.login(username='gerente', password='senha12345')
        url = reverse('inventory:bulk_list')
        response = client.post(url, {
            'kind': 'entry', 'liters': '2000',
            'purchase_amount': '8000.00', 'freight_amount': '400.00',
        })
        self.assertEqual(response.status_code, 302)
        movement = BulkMovement.objects.get(quantity=Decimal('2000'))
        self.assertEqual(movement.total_cost, Decimal('8400.00'))
        response = client.get(url)
        self.assertContains(response, 'R$ 8400,00')
        self.assertContains(response, 'R$ 4,20')

    def test_purchase_service_creates_and_reuses_liquid(self):
        first = register_bulk_purchase(
            self.business, self.user, '  Whisky  ', Decimal('50'),
            purchase_amount=Decimal('1000.00'), freight_amount=Decimal('50.00'),
        )
        self.assertEqual(first.bulk_stock.name, 'Whisky')
        self.assertEqual(first.cost_per_liter, Decimal('21.00'))
        second = register_bulk_purchase(self.business, self.user, 'WHISKY', Decimal('10'))
        self.assertEqual(second.bulk_stock_id, first.bulk_stock_id)
        self.assertEqual(bulk_balance(first.bulk_stock), Decimal('60'))
        self.assertEqual(BulkStock.objects.filter(name__iexact='whisky').count(), 1)

    def test_purchase_service_is_isolated_between_businesses(self):
        movement = register_bulk_purchase(self.other, self.other_user, 'Cachaça', Decimal('7'))
        self.assertEqual(movement.bulk_stock_id, self.other_tank.pk)
        self.assertEqual(bulk_balance(self.tank), Decimal('5000'))
        new = register_bulk_purchase(self.other, self.other_user, 'Rum', Decimal('3'))
        self.assertEqual(new.bulk_stock.business, self.other)

    def test_purchase_service_rejects_invalid_data(self):
        for name, liters in (('', '10'), ('   ', '10'), ('X', '0'), ('X', '-5'), ('X', 'abc')):
            with self.subTest(name=name, liters=liters), self.assertRaises(ValidationError):
                register_bulk_purchase(self.business, self.user, name, liters)
        self.assertFalse(BulkStock.objects.filter(name='X').exists())

    def test_failed_purchase_does_not_leave_new_liquid(self):
        with self.assertRaises(ValidationError):
            register_bulk_purchase(
                self.business, self.user, 'Gin', Decimal('10'), purchase_amount=Decimal('-1'),
            )
        self.assertFalse(BulkStock.objects.filter(name='Gin').exists())

    def test_view_rejects_cost_on_loss(self):
        client = Client()
        client.login(username='gerente', password='senha12345')
        url = reverse('inventory:bulk_list')
        client.post(url, {'kind': 'entry', 'liters': '100'})
        response = client.post(url, {
            'kind': 'loss', 'liters': '10', 'purchase_amount': '5.00',
        })
        self.assertEqual(response.status_code, 200)
        pinga = BulkStock.objects.get(business=self.business, name='Pinga')
        self.assertEqual(bulk_balance(pinga), Decimal('100'))

    def test_database_rejects_negative_amounts(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            BulkMovement.objects.create(
                business=self.business, bulk_stock=self.tank, kind='entry',
                quantity=Decimal('1'), purchase_amount=Decimal('-1'), created_by=self.user,
            )


class BottlingTests(BulkBaseTestCase):
    def test_bottling_moves_liters_to_sale_stock(self):
        bottling = bottle(self.business, self.user, self.bottle2, 10)
        self.assertEqual(bottling.liters, Decimal('20.000'))
        self.assertEqual(bulk_balance(self.tank), Decimal('4980'))
        self.assertEqual(stock_of(self.bottle2), Decimal('10'))
        self.assertEqual(bottling.bulk_movement.kind, BulkMovement.KIND_BOTTLING)
        self.assertEqual(bottling.stock_movement.kind, StockMovement.KIND_BOTTLING)

    def test_two_products_share_one_tank(self):
        bottle(self.business, self.user, self.bottle2, 10)
        bottle(self.business, self.user, self.bottle500, 4)
        self.assertEqual(bulk_balance(self.tank), Decimal('4978'))

    def test_blocked_when_tank_lacks_liters(self):
        register_bulk_loss(self.business, self.user, self.tank, Decimal('4990'))
        with self.assertRaises(ValidationError):
            bottle(self.business, self.user, self.bottle2, 6)
        self.assertEqual(bulk_balance(self.tank), Decimal('10'))
        self.assertEqual(stock_of(self.bottle2), Decimal('0'))
        self.assertFalse(Bottling.objects.exists())
        bottle(self.business, self.user, self.bottle2, 5)
        self.assertEqual(bulk_balance(self.tank), Decimal('0'))

    def test_invalid_units_and_unlinked_product(self):
        for units in (0, -1, '1.5', 'abc'):
            with self.subTest(units=units), self.assertRaises(ValidationError):
                bottle(self.business, self.user, self.bottle2, units)
        with self.assertRaises(ValidationError):
            bottle(self.business, self.user, self.beer, 1)
        self.assertFalse(Bottling.objects.exists())

    def test_other_business_product_is_rejected(self):
        foreign = Product.objects.create(
            business=self.other, name='Garrafa', sale_price=Decimal('10.00'),
            bulk_stock=self.other_tank, bulk_volume=Decimal('1.000'),
        )
        with self.assertRaises(ValidationError):
            bottle(self.business, self.user, foreign, 1)

    def test_undo_returns_liters_and_removes_units(self):
        bottling = bottle(self.business, self.user, self.bottle2, 10)
        undo_bottling(self.business, self.user, bottling)
        bottling.refresh_from_db()
        self.assertTrue(bottling.is_undone)
        self.assertEqual(bulk_balance(self.tank), Decimal('5000'))
        self.assertEqual(stock_of(self.bottle2), Decimal('0'))
        self.assertEqual(Bottling.objects.count(), 1)
        with self.assertRaises(ValidationError):
            undo_bottling(self.business, self.user, bottling)
        self.assertEqual(bulk_balance(self.tank), Decimal('5000'))

    def test_undo_blocked_when_units_were_sold(self):
        from apps.inventory.services import register_sale_output

        bottling = bottle(self.business, self.user, self.bottle2, 10)
        register_sale_output(self.business, self.user, self.bottle2, Decimal('3'))
        with self.assertRaises(ValidationError):
            undo_bottling(self.business, self.user, bottling)
        self.assertEqual(bulk_balance(self.tank), Decimal('4980'))
        self.assertEqual(stock_of(self.bottle2), Decimal('7'))

    def test_other_business_cannot_undo(self):
        bottling = bottle(self.business, self.user, self.bottle2, 1)
        with self.assertRaises(ValidationError):
            undo_bottling(self.other, self.other_user, bottling)

    def test_sale_does_not_touch_tank(self):
        from apps.customers.models import Customer
        from apps.sales.services import add_item, open_tab

        bottle(self.business, self.user, self.bottle2, 5)
        customer = Customer.objects.create(business=self.business, name='Cliente Teste')
        tab = open_tab(self.business, self.user, customer)
        add_item(self.business, self.user, tab, self.bottle2, Decimal('2'))
        self.assertEqual(stock_of(self.bottle2), Decimal('3'))
        self.assertEqual(bulk_balance(self.tank), Decimal('4990'))


class BulkProductFormTests(BulkBaseTestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')

    def _data(self, **overrides):
        data = {
            'name': 'Garrafa 1L', 'sale_price': '20.00',
            'volume_value': '1', 'volume_unit': 'l',
        }
        data.update(overrides)
        return data

    def test_create_with_liters_and_ml(self):
        self.client.post(reverse('inventory:product_create'), self._data())
        self.assertEqual(Product.objects.get(name='Garrafa 1L').bulk_volume, Decimal('1.000'))
        self.client.post(reverse('inventory:product_create'), self._data(
            name='Garrafa 750', volume_value='750', volume_unit='ml',
        ))
        self.assertEqual(Product.objects.get(name='Garrafa 750').bulk_volume, Decimal('0.750'))

    def test_volume_is_required_and_must_be_positive(self):
        for data in (
            self._data(name='A', volume_value=''),
            self._data(name='B', volume_value='0'),
            self._data(name='C', volume_value='-1'),
            self._data(name='D', volume_unit='gal'),
            self._data(name='E', sale_price='0'),
        ):
            with self.subTest(name=data['name']):
                response = self.client.post(reverse('inventory:product_create'), data)
                self.assertEqual(response.status_code, 200)
        self.assertFalse(Product.objects.filter(name__in=['A', 'B', 'C', 'D', 'E']).exists())

    def test_new_product_is_always_linked_to_own_pinga(self):
        response = self.client.post(reverse('inventory:product_create'), self._data(
            name='Garrafa 5L', volume_value='5', bulk_stock=self.other_tank.pk, unit='kg',
        ))
        self.assertEqual(response.status_code, 302)
        product = Product.objects.get(name='Garrafa 5L')
        self.assertEqual(product.bulk_stock.name, 'Pinga')
        self.assertEqual(product.bulk_stock.business, self.business)
        self.assertEqual(product.unit, 'un')
        self.assertEqual(BulkStock.objects.filter(business=self.business, name='Pinga').count(), 1)
        self.client.post(reverse('inventory:product_create'), self._data(name='Garrafa 3L', volume_value='3'))
        self.assertEqual(BulkStock.objects.filter(business=self.business, name='Pinga').count(), 1)

    def test_form_only_shows_name_volume_and_price(self):
        response = self.client.get(reverse('inventory:product_create'))
        self.assertEqual(
            list(response.context['form'].fields), ['name', 'volume_value', 'volume_unit', 'sale_price']
        )
        self.assertNotContains(response, 'min_stock')
        self.assertNotContains(response, 'bulk_stock')

    def test_edit_shows_existing_volume_in_ml(self):
        response = self.client.get(reverse('inventory:product_update', args=[self.bottle500.pk]))
        form = response.context['form']
        self.assertEqual(form.initial['volume_unit'], 'ml')
        self.assertEqual(form.initial['volume_value'], Decimal('500'))

    def test_edit_updates_volume_and_price_and_keeps_other_data(self):
        self.bottle2.code = 'ABC'
        self.bottle2.cost_price = Decimal('10.00')
        self.bottle2.save()
        response = self.client.post(
            reverse('inventory:product_update', args=[self.bottle2.pk]),
            self._data(name='Garrafa 2L', volume_value='750', volume_unit='ml', sale_price='45.00'),
        )
        self.assertEqual(response.status_code, 302)
        self.bottle2.refresh_from_db()
        self.assertEqual(self.bottle2.bulk_volume, Decimal('0.750'))
        self.assertEqual(self.bottle2.sale_price, Decimal('45.00'))
        self.assertEqual(self.bottle2.code, 'ABC')
        self.assertEqual(self.bottle2.cost_price, Decimal('10.00'))
        self.assertEqual(self.bottle2.bulk_stock.name, 'Pinga')

    def test_list_shows_volume_badge(self):
        response = self.client.get(reverse('inventory:product_list'))
        self.assertContains(response, '500 mL')
        self.assertContains(response, '2 L')


class BulkViewTests(BulkBaseTestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')

    def test_bottle_via_view_and_blocked_message(self):
        response = self.client.post(reverse('inventory:bottle'), {
            'product': self.bottle2.pk, 'units': '10',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(bulk_balance(self.tank), Decimal('4980'))
        response = self.client.post(reverse('inventory:bottle'), {
            'product': self.bottle2.pk, 'units': '99999',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(bulk_balance(self.tank), Decimal('4980'))
        self.assertEqual(Bottling.objects.count(), 1)

    def test_product_from_other_business_rejected_by_view(self):
        foreign = Product.objects.create(
            business=self.other, name='Garrafa X', sale_price=Decimal('10.00'),
            bulk_stock=self.other_tank, bulk_volume=Decimal('1.000'),
        )
        self.client.post(reverse('inventory:bottle'), {'product': foreign.pk, 'units': '1'})
        self.assertFalse(Bottling.objects.exists())

    def test_undo_via_view_and_isolation(self):
        bottling = bottle(self.business, self.user, self.bottle2, 3)
        self.client.post(reverse('inventory:bottling_undo', args=[bottling.pk]))
        bottling.refresh_from_db()
        self.assertTrue(bottling.is_undone)
        foreign = Bottling.objects.get(pk=bottling.pk)
        other_client = Client()
        other_client.login(username='outro', password='senha12345')
        response = other_client.post(reverse('inventory:bottling_undo', args=[foreign.pk]))
        self.assertEqual(response.status_code, 404)

    def test_tank_views_isolated_between_businesses(self):
        self.client.post(reverse('inventory:bulk_list'), {'kind': 'entry', 'liters': '5'})
        self.assertEqual(bulk_balance(self.other_tank), Decimal('0'))
        response = self.client.get(reverse('inventory:bulk_list'))
        self.assertNotContains(response, 'Registros anteriores de estoque bruto')
        self.assertNotContains(response, 'Cachaça')
        self.assertEqual(bulk_balance(self.tank), Decimal('5000'))

    def test_purchase_via_view_always_goes_to_pinga(self):
        response = self.client.post(reverse('inventory:bulk_list'), {
            'kind': 'entry', 'liters': '300', 'purchase_amount': '1500.00', 'freight_amount': '90.00',
        })
        self.assertEqual(response.status_code, 302)
        pinga = BulkStock.objects.get(business=self.business, name='Pinga')
        self.assertEqual(bulk_balance(pinga), Decimal('300'))
        movement = BulkMovement.objects.get(bulk_stock=pinga)
        self.assertEqual(movement.total_cost, Decimal('1590.00'))
        self.assertEqual(movement.cost_per_liter, Decimal('5.30'))
        # Segunda entrada soma na mesma Pinga.
        self.client.post(reverse('inventory:bulk_list'), {'kind': 'entry', 'liters': '100'})
        self.assertEqual(bulk_balance(pinga), Decimal('400'))
        self.assertEqual(
            BulkStock.objects.filter(business=self.business, name='Pinga').count(), 1
        )

    def test_purchase_via_view_ignores_name_sent_by_browser(self):
        self.client.post(reverse('inventory:bulk_list'), {
            'name': 'Vodka', 'kind': 'entry', 'liters': '50',
        })
        self.assertFalse(BulkStock.objects.filter(name='Vodka').exists())
        pinga = BulkStock.objects.get(business=self.business, name='Pinga')
        self.assertEqual(bulk_balance(pinga), Decimal('50'))
        self.assertEqual(bulk_balance(self.tank), Decimal('5000'))

    def test_purchase_form_has_no_name_field(self):
        response = self.client.get(reverse('inventory:bulk_list'))
        self.assertNotContains(response, 'name="name"')
        self.assertContains(response, 'name="liters"')

    def test_purchase_via_view_requires_valid_liters_and_amounts(self):
        for data in (
            {'kind': 'entry', 'liters': '0'},
            {'kind': 'entry', 'liters': '-5'},
            {'kind': 'entry', 'liters': '10', 'freight_amount': '-1'},
        ):
            with self.subTest(data=data):
                response = self.client.post(reverse('inventory:bulk_list'), data)
                self.assertEqual(response.status_code, 200)
        self.assertFalse(BulkStock.objects.filter(name='Pinga').exists())

    def test_empty_pinga_and_movements(self):
        response = self.client.get(reverse('inventory:bulk_list'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['current_balance'], 0)
        self.assertFalse(BulkStock.objects.filter(business=self.business, name='Pinga').exists())
        self.assertContains(response, 'Nenhuma movimentação registrada.')

        url = reverse('inventory:bulk_list')
        self.assertEqual(self.client.post(url, {'kind': 'loss', 'liters': '1'}).status_code, 200)
        self.assertEqual(self.client.post(url, {'kind': 'entry', 'liters': '100'}).status_code, 302)
        self.assertEqual(self.client.post(url, {'kind': 'loss', 'liters': '30'}).status_code, 302)
        self.assertEqual(self.client.post(url, {
            'kind': 'adjustment', 'liters': '-10', 'reason': 'Contagem',
        }).status_code, 302)
        self.assertEqual(self.client.post(url, {'kind': 'loss', 'liters': '100'}).status_code, 200)
        pinga = BulkStock.objects.get(business=self.business, name='Pinga')
        self.assertEqual(bulk_balance(pinga), Decimal('60'))
        response = self.client.get(url)
        self.assertEqual(len(response.context['movements']), 3)

    def test_bulk_page_shows_bottled_liters_in_stock(self):
        response = self.client.get(reverse('inventory:bulk_list'))
        self.assertEqual(response.context['bottled_liters'], Decimal('0'))
        self.assertEqual(response.context['bottled_items'], [])
        self.assertContains(response, 'Nenhuma garrafa em estoque')

        bottle(self.business, self.user, self.bottle2, 10)    # 10 x 2 L = 20 L
        bottle(self.business, self.user, self.bottle500, 4)   # 4 x 0,5 L = 2 L
        response = self.client.get(reverse('inventory:bulk_list'))
        self.assertEqual(response.context['bottled_liters'], Decimal('22'))
        self.assertEqual(response.context['bottled_units'], Decimal('14'))
        self.assertEqual(len(response.context['bottled_items']), 2)

        # Venda reduz o engarrafado em estoque (3 x 2 L = 6 L a menos).
        from apps.inventory.services import register_sale_output
        register_sale_output(self.business, self.user, self.bottle2, Decimal('3'))
        response = self.client.get(reverse('inventory:bulk_list'))
        self.assertEqual(response.context['bottled_liters'], Decimal('16'))
        # O tanque não muda com a venda.
        self.assertEqual(bulk_balance(self.tank), Decimal('4978'))

    def test_bottled_liters_ignore_other_business(self):
        foreign = Product.objects.create(
            business=self.other, name='Garrafa Z', sale_price=Decimal('10.00'),
            bulk_stock=self.other_tank, bulk_volume=Decimal('1.000'),
        )
        register_entry(self.other, self.other_user, foreign, Decimal('50'))
        response = self.client.get(reverse('inventory:bulk_list'))
        self.assertEqual(response.context['bottled_liters'], Decimal('0'))
        self.assertEqual(response.context['bottled_items'], [])

    def test_bottle_page_exposes_preview_data_per_product(self):
        bottle(self.business, self.user, self.bottle2, 3)
        response = self.client.get(reverse('inventory:bottle'))
        self.assertEqual(response.status_code, 200)
        products = {p.pk: p for p in response.context['products']}
        self.assertEqual(set(products), {self.bottle2.pk, self.bottle500.pk})
        self.assertEqual(products[self.bottle2.pk].tank_balance, Decimal('4994'))
        self.assertEqual(products[self.bottle2.pk].sale_stock, Decimal('3'))
        self.assertContains(response, 'data-volume="2.000"')
        self.assertContains(response, 'data-tank="4994.000"')
        self.assertContains(response, 'data-bottle-form')

    def test_bottle_page_does_not_list_other_business_products(self):
        foreign = Product.objects.create(
            business=self.other, name='Garrafa Alheia', sale_price=Decimal('10.00'),
            bulk_stock=self.other_tank, bulk_volume=Decimal('1.000'),
        )
        response = self.client.get(reverse('inventory:bottle'))
        self.assertNotContains(response, 'Garrafa Alheia')
        self.assertNotIn(foreign.pk, [p.pk for p in response.context['products']])

    def test_bottle_page_keeps_selection_after_blocked_operation(self):
        response = self.client.post(reverse('inventory:bottle'), {
            'product': self.bottle2.pk, 'units': '99999',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_product'], str(self.bottle2.pk))
        self.assertContains(response, 'checked')
        self.assertEqual(bulk_balance(self.tank), Decimal('5000'))

    def test_main_menu_has_stock_link_instead_of_bottle(self):
        response = self.client.get(reverse('inventory:product_list'))
        bulk_url = reverse('inventory:bulk_list')
        bottle_link = f'<a class="nv-link" href="{reverse("inventory:bottle")}">Engarrafar</a>'
        self.assertContains(response, f'href="{bulk_url}"')
        self.assertNotContains(response, bottle_link)

    def test_csrf_is_enforced(self):
        client = Client(enforce_csrf_checks=True)
        client.login(username='gerente', password='senha12345')
        response = client.post(reverse('inventory:bottle'), {
            'product': self.bottle2.pk, 'units': '1',
        })
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Bottling.objects.exists())


class DeactivateProductTests(BulkBaseTestCase):
    def test_deactivate_returns_remaining_bottles_to_tank(self):
        from apps.inventory.services import deactivate_product, register_sale_output

        bottle(self.business, self.user, self.bottle2, 10)
        register_sale_output(self.business, self.user, self.bottle2, Decimal('3'))
        self.assertEqual(bulk_balance(self.tank), Decimal('4980'))
        units, liters = deactivate_product(self.business, self.user, self.bottle2)
        self.assertEqual(units, Decimal('7'))
        self.assertEqual(liters, Decimal('14'))
        self.bottle2.refresh_from_db()
        self.assertFalse(self.bottle2.is_active)
        self.assertEqual(stock_of(self.bottle2), Decimal('0'))
        self.assertEqual(bulk_balance(self.tank), Decimal('4994'))
        self.assertTrue(StockMovement.objects.filter(
            product=self.bottle2, kind=StockMovement.KIND_RETURN_TO_BULK,
            quantity=Decimal('-7'),
        ).exists())
        self.assertTrue(BulkMovement.objects.filter(
            bulk_stock=self.tank, kind=BulkMovement.KIND_RETURN_FROM_PRODUCT,
            quantity=Decimal('14'),
        ).exists())
        # Histórico preservado: o engarrafamento original continua lá.
        self.assertEqual(Bottling.objects.count(), 1)

    def test_deactivate_without_stock_only_inactivates(self):
        from apps.inventory.services import deactivate_product

        before = BulkMovement.objects.count()
        units, liters = deactivate_product(self.business, self.user, self.bottle500)
        self.assertEqual((units, liters), (Decimal('0'), Decimal('0')))
        self.bottle500.refresh_from_db()
        self.assertFalse(self.bottle500.is_active)
        self.assertEqual(BulkMovement.objects.count(), before)
        self.assertFalse(StockMovement.objects.filter(product=self.bottle500).exists())

    def test_cannot_deactivate_twice_or_other_business_product(self):
        from apps.inventory.services import deactivate_product

        deactivate_product(self.business, self.user, self.bottle500)
        with self.assertRaises(ValidationError):
            deactivate_product(self.business, self.user, self.bottle500)
        with self.assertRaises(ValidationError):
            deactivate_product(self.other, self.other_user, self.bottle2)
        self.bottle2.refresh_from_db()
        self.assertTrue(self.bottle2.is_active)

    def test_reactivating_does_not_bring_bottles_back(self):
        client = Client()
        client.login(username='gerente', password='senha12345')
        bottle(self.business, self.user, self.bottle2, 5)
        url = reverse('inventory:product_toggle_active', args=[self.bottle2.pk])
        client.post(url)
        client.post(url)
        self.bottle2.refresh_from_db()
        self.assertTrue(self.bottle2.is_active)
        self.assertEqual(stock_of(self.bottle2), Decimal('0'))
        self.assertEqual(bulk_balance(self.tank), Decimal('5000'))

    def test_view_deactivates_and_reports_returned_liters(self):
        client = Client()
        client.login(username='gerente', password='senha12345')
        bottle(self.business, self.user, self.bottle500, 4)
        response = client.post(
            reverse('inventory:product_toggle_active', args=[self.bottle500.pk]), follow=True,
        )
        self.assertContains(response, 'voltaram para o estoque bruto')
        self.assertEqual(bulk_balance(self.tank), Decimal('5000'))

    def test_list_warns_before_returning_bottles(self):
        client = Client()
        client.login(username='gerente', password='senha12345')
        bottle(self.business, self.user, self.bottle2, 3)
        response = client.get(reverse('inventory:product_list'))
        self.assertContains(response, 'voltarão para o estoque bruto')

    def test_operator_cannot_deactivate(self):
        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        client = Client()
        client.login(username='gerente', password='senha12345')
        response = client.post(
            reverse('inventory:product_toggle_active', args=[self.bottle2.pk])
        )
        self.assertEqual(response.status_code, 403)
        self.bottle2.refresh_from_db()
        self.assertTrue(self.bottle2.is_active)

    def test_inactive_product_cannot_be_bottled_or_sold(self):
        from apps.customers.models import Customer
        from apps.sales.services import add_item, open_tab

        bottle(self.business, self.user, self.bottle2, 2)
        from apps.inventory.services import deactivate_product
        deactivate_product(self.business, self.user, self.bottle2)
        with self.assertRaises(ValidationError):
            bottle(self.business, self.user, self.bottle2, 1)
        customer = Customer.objects.create(business=self.business, name='Cliente X')
        tab = open_tab(self.business, self.user, customer)
        with self.assertRaises(ValidationError):
            add_item(self.business, self.user, tab, self.bottle2, Decimal('1'))


class BulkOperatorTests(BulkBaseTestCase):
    def setUp(self):
        super().setUp()
        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')

    def test_operator_can_bottle(self):
        self.assertEqual(self.client.get(reverse('inventory:bottle')).status_code, 200)
        response = self.client.post(reverse('inventory:bottle'), {
            'product': self.bottle2.pk, 'units': '2',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(bulk_balance(self.tank), Decimal('4996'))

    def test_operator_cannot_manage_tanks_or_undo(self):
        bottling = bottle(self.business, self.user, self.bottle2, 2)
        self.assertEqual(self.client.get(reverse('inventory:bulk_list')).status_code, 403)
        self.assertEqual(self.client.post(
            reverse('inventory:bulk_list'),
            {'kind': 'entry', 'liters': '10'},
        ).status_code, 403)
        self.assertEqual(self.client.post(
            reverse('inventory:bottling_undo', args=[bottling.pk])
        ).status_code, 403)
        bottling.refresh_from_db()
        self.assertFalse(bottling.is_undone)
        self.assertEqual(bulk_balance(self.tank), Decimal('4996'))

    def test_operator_menu_keeps_bottle_and_hides_stock(self):
        response = self.client.get(reverse('inventory:bottle'))
        self.assertContains(response, f'href="{reverse("inventory:bottle")}" title="Engarrafar"')
        self.assertNotContains(response, f'href="{reverse("inventory:bulk_list")}"')

    def test_operator_does_not_see_undo_button(self):
        bottling = bottle(self.business, self.user, self.bottle2, 2)
        response = self.client.get(reverse('inventory:bottle'))
        self.assertNotContains(response, reverse('inventory:bottling_undo', args=[bottling.pk]))
