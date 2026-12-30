from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.urls import reverse

from apps.businesses.models import Business, BusinessOwner
from apps.businesses.services import OPERATOR_GROUP_NAME

from .models import Product, StockMovement
from .services import (
    undo_stock_movement,
    register_adjustment,
    register_entry,
    register_loss,
    register_sale_output,
    register_sale_reversal,
    stock_of,
)

User = get_user_model()


class InventoryBaseTestCase(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa A')
        self.other = Business.objects.create(name='Empresa B')
        self.user = User.objects.create_user(username='gerente', password='senha12345')
        self.other_user = User.objects.create_user(username='outro', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        BusinessOwner.objects.create(user=self.other_user, business=self.other)
        self.product = Product.objects.create(
            business=self.business, name='Cerveja', sale_price=Decimal('8.00'),
            cost_price=Decimal('4.00'),
        )
        self.other_product = Product.objects.create(
            business=self.other, name='Cerveja', sale_price=Decimal('9.00'),
        )
        self.kg_product = Product.objects.create(
            business=self.business, name='Queijo', unit='kg', sale_price=Decimal('40.00'),
        )


class StockMovementServiceTests(InventoryBaseTestCase):
    def test_stock_is_the_sum_of_movements(self):
        register_entry(self.business, self.user, self.product, Decimal('10'))
        register_loss(self.business, self.user, self.product, Decimal('2'))
        register_adjustment(self.business, self.user, self.product, Decimal('-1'), 'Contagem')
        register_adjustment(self.business, self.user, self.product, Decimal('3'), 'Contagem')
        self.assertEqual(stock_of(self.product), Decimal('10'))
        self.assertEqual(self.product.stock, Decimal('10'))
        self.assertEqual(self.product.movements.count(), 4)

    def test_sale_output_and_reversal(self):
        register_entry(self.business, self.user, self.product, Decimal('5'))
        movement = register_sale_output(self.business, self.user, self.product, Decimal('2'))
        self.assertEqual(movement.quantity, Decimal('-2'))
        self.assertEqual(stock_of(self.product), Decimal('3'))
        register_sale_reversal(self.business, self.user, self.product, Decimal('2'))
        self.assertEqual(stock_of(self.product), Decimal('5'))

    def test_insufficient_stock_blocks_sale_output(self):
        register_entry(self.business, self.user, self.product, Decimal('1'))
        with self.assertRaises(ValidationError) as ctx:
            register_sale_output(self.business, self.user, self.product, Decimal('3'))
        self.assertIn('disponível 1', str(ctx.exception))
        self.assertEqual(stock_of(self.product), Decimal('1'))
        self.assertFalse(
            StockMovement.objects.filter(kind=StockMovement.KIND_SALE).exists()
        )

    def test_sale_output_of_exact_stock_is_allowed(self):
        register_entry(self.business, self.user, self.product, Decimal('3'))
        register_sale_output(self.business, self.user, self.product, Decimal('3'))
        self.assertEqual(stock_of(self.product), Decimal('0'))
        with self.assertRaises(ValidationError):
            register_sale_output(self.business, self.user, self.product, Decimal('1'))

    def test_invalid_quantities_are_rejected(self):
        for value in ('0', '-1', 'abc', 'NaN', 'Infinity'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                register_entry(self.business, self.user, self.product, value)
        with self.assertRaises(ValidationError):
            register_loss(self.business, self.user, self.product, Decimal('-1'))
        with self.assertRaises(ValidationError):
            register_adjustment(self.business, self.user, self.product, Decimal('0'), 'x')
        self.assertFalse(StockMovement.objects.exists())

    def test_adjustment_requires_reason(self):
        with self.assertRaises(ValidationError):
            register_adjustment(self.business, self.user, self.product, Decimal('1'), '  ')

    def test_unit_product_rejects_fractions_but_kg_accepts(self):
        with self.assertRaises(ValidationError):
            register_entry(self.business, self.user, self.product, Decimal('1.5'))
        register_entry(self.business, self.user, self.kg_product, Decimal('1.500'))
        self.assertEqual(stock_of(self.kg_product), Decimal('1.5'))

    def test_product_from_other_business_is_rejected(self):
        with self.assertRaises(ValidationError):
            register_entry(self.business, self.user, self.other_product, Decimal('1'))
        self.assertFalse(StockMovement.objects.exists())

    def test_movements_are_immutable(self):
        movement = register_entry(self.business, self.user, self.product, Decimal('4'))
        movement.quantity = Decimal('100')
        with self.assertRaises(ValidationError):
            movement.save()
        with self.assertRaises(ValidationError):
            movement.delete()
        movement.refresh_from_db()
        self.assertEqual(movement.quantity, Decimal('4'))

    def test_database_rejects_zero_quantity_and_invalid_prices(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            StockMovement.objects.create(
                business=self.business, product=self.product, kind='entry',
                quantity=Decimal('0'), created_by=self.user,
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.create(
                business=self.business, name='Grátis', sale_price=Decimal('0'),
            )

    def test_duplicate_product_name_is_rejected_per_business(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.create(
                business=self.business, name='Cerveja', sale_price=Decimal('1.00'),
            )

    def test_stock_is_isolated_between_businesses(self):
        register_entry(self.business, self.user, self.product, Decimal('7'))
        register_entry(self.other, self.other_user, self.other_product, Decimal('99'))
        self.assertEqual(stock_of(self.product), Decimal('7'))
        self.assertEqual(stock_of(self.other_product), Decimal('99'))


class InventoryViewTests(InventoryBaseTestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')

    def test_requires_login(self):
        response = Client().get(reverse('inventory:product_list'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)

    def test_list_shows_only_own_products(self):
        Product.objects.create(business=self.other, name='Secreto', sale_price=Decimal('1.00'))
        response = self.client.get(reverse('inventory:product_list'))
        self.assertContains(response, 'Cerveja')
        self.assertNotContains(response, 'Secreto')

    def test_create_product_sets_business_from_user(self):
        response = self.client.post(reverse('inventory:product_create'), {
            'name': 'Garrafa 500 mL', 'volume_value': '500', 'volume_unit': 'ml',
            'sale_price': '6.50', 'business': self.other.pk,
            'bulk_stock': '', 'unit': 'kg',
        })
        self.assertEqual(response.status_code, 302)
        product = Product.objects.get(name='Garrafa 500 mL')
        self.assertEqual(product.business, self.business)
        self.assertEqual(product.stock, 0)
        # Tudo é Pinga e vendido por unidade, definido no backend.
        self.assertEqual(product.bulk_stock.name, 'Pinga')
        self.assertEqual(product.bulk_stock.business, self.business)
        self.assertEqual(product.bulk_volume, Decimal('0.500'))
        self.assertEqual(product.unit, 'un')

    def test_invalid_product_data_is_rejected(self):
        for data in (
            {'name': 'X', 'volume_value': '500', 'volume_unit': 'ml', 'sale_price': '0'},
            {'name': 'Y', 'sale_price': '5'},
            {'name': 'Z', 'volume_value': '0', 'volume_unit': 'l', 'sale_price': '5'},
            {'name': 'cerveja', 'volume_value': '1', 'volume_unit': 'l', 'sale_price': '5'},
        ):
            with self.subTest(data=data):
                response = self.client.post(reverse('inventory:product_create'), data)
                self.assertEqual(response.status_code, 200)
        self.assertEqual(Product.objects.filter(business=self.business).count(), 2)

    def test_cannot_access_other_business_product(self):
        for name in ('inventory:product_update', 'inventory:stock_movement'):
            self.assertEqual(
                self.client.get(reverse(name, args=[self.other_product.pk])).status_code, 404
            )
        self.assertEqual(self.client.post(
            reverse('inventory:product_toggle_active', args=[self.other_product.pk])
        ).status_code, 404)
        self.assertFalse(StockMovement.objects.exists())

    def test_movements_page_has_no_manual_registration_form(self):
        url = reverse('inventory:stock_movement', args=[self.product.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Registrar movimento')
        self.assertNotContains(response, 'name="kind"')
        # Sem POST de registro: a tela só aceita leitura.
        self.assertEqual(self.client.post(url, {'kind': 'entry', 'quantity': '5'}).status_code, 405)
        self.assertFalse(StockMovement.objects.exists())

    def test_operator_cannot_manage_products_or_stock(self):
        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        self.assertEqual(self.client.get(reverse('inventory:product_list')).status_code, 403)
        self.assertEqual(self.client.post(reverse('inventory:product_create'), {
            'name': 'Novo', 'volume_value': '1', 'volume_unit': 'l', 'sale_price': '5',
        }).status_code, 403)
        self.assertEqual(
            self.client.get(reverse('inventory:stock_movement', args=[self.product.pk])).status_code,
            403,
        )
        self.assertFalse(StockMovement.objects.exists())
        self.assertFalse(Product.objects.filter(name='Novo').exists())

    def test_undo_creates_reversal_and_restores_balance(self):
        entry = register_entry(self.business, self.user, self.product, Decimal('10'))
        loss = register_loss(self.business, self.user, self.product, Decimal('3'))
        self.assertEqual(stock_of(self.product), Decimal('7'))
        response = self.client.post(reverse('inventory:stock_movement_undo', args=[loss.pk]))
        self.assertRedirects(
            response, reverse('inventory:stock_movement', args=[self.product.pk])
        )
        self.assertEqual(stock_of(self.product), Decimal('10'))
        undo = StockMovement.objects.get(reverses=loss)
        self.assertEqual(undo.kind, StockMovement.KIND_UNDO)
        self.assertEqual(undo.quantity, Decimal('3'))
        self.assertEqual(undo.created_by, self.user)
        # Nada foi apagado nem alterado.
        self.assertTrue(StockMovement.objects.filter(pk=loss.pk).exists())
        self.assertTrue(StockMovement.objects.filter(pk=entry.pk).exists())
        loss.refresh_from_db()
        self.assertEqual(loss.quantity, Decimal('-3'))

    def test_undo_only_once_and_not_for_reversals(self):
        entry = register_entry(self.business, self.user, self.product, Decimal('5'))
        undo = undo_stock_movement(self.business, self.user, entry)
        with self.assertRaises(ValidationError):
            undo_stock_movement(self.business, self.user, entry)
        with self.assertRaises(ValidationError):
            undo_stock_movement(self.business, self.user, undo)
        self.assertEqual(stock_of(self.product), Decimal('0'))
        self.assertEqual(StockMovement.objects.count(), 2)

    def test_undo_rejects_sales_and_other_business(self):
        register_entry(self.business, self.user, self.product, Decimal('5'))
        sale = register_sale_output(self.business, self.user, self.product, Decimal('1'))
        with self.assertRaises(ValidationError):
            undo_stock_movement(self.business, self.user, sale)
        foreign = register_entry(self.other, self.other_user, self.other_product, Decimal('4'))
        with self.assertRaises(ValidationError):
            undo_stock_movement(self.business, self.user, foreign)
        self.assertEqual(
            self.client.post(
                reverse('inventory:stock_movement_undo', args=[foreign.pk])
            ).status_code, 404,
        )
        self.assertEqual(stock_of(self.other_product), Decimal('4'))

    def test_undo_button_shown_only_for_undoable_movements(self):
        entry = register_entry(self.business, self.user, self.product, Decimal('5'))
        sale = register_sale_output(self.business, self.user, self.product, Decimal('1'))
        response = self.client.get(reverse('inventory:stock_movement', args=[self.product.pk]))
        self.assertContains(response, reverse('inventory:stock_movement_undo', args=[entry.pk]))
        self.assertNotContains(response, reverse('inventory:stock_movement_undo', args=[sale.pk]))
        undo_stock_movement(self.business, self.user, entry)
        response = self.client.get(reverse('inventory:stock_movement', args=[self.product.pk]))
        self.assertNotContains(response, reverse('inventory:stock_movement_undo', args=[entry.pk]))

    def test_operator_and_csrf_cannot_undo(self):
        entry = register_entry(self.business, self.user, self.product, Decimal('5'))
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.login(username='gerente', password='senha12345')
        self.assertEqual(csrf_client.post(
            reverse('inventory:stock_movement_undo', args=[entry.pk])
        ).status_code, 403)
        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        self.assertEqual(self.client.post(
            reverse('inventory:stock_movement_undo', args=[entry.pk])
        ).status_code, 403)
        self.assertEqual(stock_of(self.product), Decimal('5'))
        self.assertFalse(StockMovement.objects.filter(reverses=entry).exists())

    def test_product_list_shows_totals(self):
        register_entry(self.business, self.user, self.product, Decimal('4'))
        response = self.client.get(reverse('inventory:product_list'))
        self.assertEqual(response.context['active_count'], 2)
        self.assertEqual(response.context['total_units'], Decimal('4'))
        self.assertContains(response, 'Movimentações')

    def test_toggle_active(self):
        self.client.post(reverse('inventory:product_toggle_active', args=[self.product.pk]))
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_active)
