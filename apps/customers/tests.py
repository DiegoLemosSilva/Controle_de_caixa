from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.businesses.models import Business, BusinessOwner
from apps.receivables.models import Receivable
from apps.receivables.services import create_receivable, register_customer_payment
from apps.revenues.models import Revenue

from .models import Customer

User = get_user_model()


class CustomerRegistrationViewTests(TestCase):
    """Clientes: apenas cadastro, sem lançamentos nem saldos de fiado."""

    def setUp(self):
        self.business = Business.objects.create(name='Empresa Teste')
        self.user = User.objects.create_user(username='gerente', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.customer = Customer.objects.create(business=self.business, name='Baiano')
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')

    def test_list_shows_registration_only_without_fiado_data(self):
        create_receivable(
            self.business, self.customer, Decimal('40.00'), timezone.localdate()
        )
        response = self.client.get(reverse('customers:customer_list'))
        self.assertContains(response, 'Baiano')
        self.assertContains(response, reverse('customers:customer_update', args=[self.customer.pk]))
        self.assertNotContains(response, reverse('receivables:fiado_account', args=[self.customer.pk]))
        self.assertNotContains(response, 'Ver fiado')
        self.assertNotContains(response, 'Saldo em aberto')
        self.assertNotIn('total_open_credit', response.context)

    def test_create_and_update_customer(self):
        response = self.client.post(reverse('customers:customer_create'), {
            'name': 'Novo Cliente', 'phone': '1199999', 'is_active': 'on',
        })
        self.assertEqual(response.status_code, 302)
        created = Customer.objects.get(name='Novo Cliente')
        self.assertEqual(created.business, self.business)
        response = self.client.post(
            reverse('customers:customer_update', args=[created.pk]),
            {'name': 'Cliente Editado', 'phone': '', 'is_active': 'on'},
        )
        self.assertEqual(response.status_code, 302)
        created.refresh_from_db()
        self.assertEqual(created.name, 'Cliente Editado')

    def test_customers_no_longer_handle_fiado_routes(self):
        from django.urls import NoReverseMatch

        for name in ('customers:customer_detail', 'customers:receivable_quick_create'):
            with self.assertRaises(NoReverseMatch):
                reverse(name, args=[self.customer.pk] if 'detail' in name else [])


class CustomerDetailViewTests(TestCase):
    """
    Conta de fiado do cliente (módulo Fiados): valor total devido, lançamento
    direto de fiado, recebimento (distribuído automaticamente) e histórico.
    """

    def setUp(self):
        self.business = Business.objects.create(name='Empresa Teste')
        self.user = User.objects.create_user(username='operador', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.customer = Customer.objects.create(business=self.business, name='Baiano')

        self.client = Client()
        self.client.login(username='operador', password='senha12345')
        self.url = reverse('receivables:fiado_account', args=[self.customer.pk])

    def _fiado(self, amount, description=''):
        return create_receivable(
            self.business, self.customer, Decimal(amount), timezone.localdate(), description
        )

    def test_detail_shows_total_open_balance(self):
        self._fiado('40.00')
        response = self.client.get(self.url)
        self.assertEqual(response.context['open_balance'], Decimal('40.00'))
        self.assertTrue(response.context['has_open_receivable'])

    def test_detail_hides_payment_button_without_open_receivable(self):
        response = self.client.get(self.url)
        self.assertFalse(response.context['has_open_receivable'])
        self.assertNotContains(response, 'Receber pagamento')

    def test_add_receivable_via_detail_view(self):
        response = self.client.post(self.url, data={
            'add_receivable': '1',
            'date': timezone.localdate().isoformat(),
            'amount': '35.50',
            'description': 'Compras do dia 10',
        })
        self.assertEqual(response.status_code, 200)
        receivable = Receivable.objects.get(customer=self.customer)
        self.assertEqual(receivable.original_amount, Decimal('35.50'))
        self.assertEqual(receivable.description, 'Compras do dia 10')
        self.assertFalse(Revenue.objects.exists())

    def test_add_receivable_rejects_invalid_amount(self):
        self.client.post(self.url, data={
            'add_receivable': '1',
            'date': timezone.localdate().isoformat(),
            'amount': '0',
        })
        self.assertFalse(Receivable.objects.exists())

    def test_history_includes_purchase_and_payment_entries(self):
        self._fiado('50.00')
        register_customer_payment(self.customer, self.user, Decimal('20.00'), 'dinheiro', timezone.now())

        response = self.client.get(self.url)
        history = response.context['history']

        purchase_entries = [entry for entry in history if entry['type'] == 'purchase']
        payment_entries = [entry for entry in history if entry['type'] == 'payment']

        self.assertEqual(len(purchase_entries), 1)
        self.assertEqual(len(payment_entries), 1)
        self.assertEqual(payment_entries[0]['payment'].amount, Decimal('20.00'))

    def test_register_payment_via_detail_view_reduces_balance_without_revenue(self):
        receivable = self._fiado('50.00')

        response = self.client.post(self.url, data={
            'paid_at': timezone.localdate().isoformat(),
            'amount': '20.00',
            'method': 'dinheiro',
        })
        self.assertEqual(response.status_code, 200)

        receivable.refresh_from_db()
        self.assertEqual(receivable.balance, Decimal('30.00'))
        self.assertFalse(Revenue.objects.exists())

    def test_other_business_customer_detail_is_not_accessible(self):
        other = Business.objects.create(name='Outra')
        foreign = Customer.objects.create(business=other, name='Estranho')
        response = self.client.get(reverse('receivables:fiado_account', args=[foreign.pk]))
        self.assertEqual(response.status_code, 404)


class ReceivableQuickCreateViewTests(TestCase):
    """Tela de atalho para lançar fiado escolhendo o cliente."""

    def setUp(self):
        self.business = Business.objects.create(name='Empresa Teste')
        self.other_business = Business.objects.create(name='Outra')
        self.user = User.objects.create_user(username='gerente', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.customer = Customer.objects.create(
            business=self.business, name='Baiano', credit_limit=Decimal('50.00')
        )
        self.inactive = Customer.objects.create(
            business=self.business, name='Inativo', is_active=False
        )
        self.foreign = Customer.objects.create(business=self.other_business, name='Estranho')
        self.client = Client()
        self.client.login(username='gerente', password='senha12345')
        self.url = reverse('receivables:fiado_create')

    def _post(self, customer, **overrides):
        data = {
            'customer': customer.pk,
            'date': timezone.localdate().isoformat(),
            'amount': '30.00',
            'description': 'Compras',
        }
        data.update(overrides)
        return self.client.post(self.url, data)

    def test_page_lists_only_active_customers_of_own_business(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Baiano')
        self.assertNotContains(response, 'Inativo')
        self.assertNotContains(response, 'Estranho')

    def test_creates_receivable_without_revenue_and_redirects_to_customer(self):
        response = self._post(self.customer)
        self.assertRedirects(
            response, reverse('receivables:fiado_account', args=[self.customer.pk])
        )
        receivable = Receivable.objects.get()
        self.assertEqual(receivable.customer, self.customer)
        self.assertEqual(receivable.business, self.business)
        self.assertEqual(receivable.original_amount, Decimal('30.00'))
        self.assertFalse(Revenue.objects.exists())

    def test_rejects_inactive_and_other_business_customers(self):
        for customer in (self.inactive, self.foreign):
            with self.subTest(customer=customer.name):
                response = self._post(customer)
                self.assertEqual(response.status_code, 200)
        self.assertFalse(Receivable.objects.exists())

    def test_rejects_invalid_amount(self):
        for value in ('0', '-5', 'abc'):
            with self.subTest(value=value):
                self.assertEqual(self._post(self.customer, amount=value).status_code, 200)
        self.assertFalse(Receivable.objects.exists())

    def test_over_limit_warns_but_records(self):
        response = self._post(self.customer, amount='60.00')
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Receivable.objects.filter(customer=self.customer).exists())
        follow = self.client.get(response.url)
        self.assertContains(follow, 'limite de fiado')

    def test_requires_login_and_blocks_operator(self):
        anonymous = Client().get(self.url)
        self.assertEqual(anonymous.status_code, 302)
        self.assertIn('/login/', anonymous.url)

        from django.contrib.auth.models import Group

        from apps.businesses.services import OPERATOR_GROUP_NAME

        operator = User.objects.create_user(username='operador', password='senha12345')
        BusinessOwner.objects.create(user=operator, business=self.other_business)
        operator.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        client = Client()
        client.login(username='operador', password='senha12345')
        self.assertEqual(client.get(self.url).status_code, 403)


class RegisterCustomerPaymentServiceTests(TestCase):
    """Recebimento agregado: distribuição FIFO entre os fiados em aberto."""

    def setUp(self):
        self.business = Business.objects.create(name='Empresa Teste')
        self.user = User.objects.create_user(username='operador', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.customer = Customer.objects.create(business=self.business, name='Baiano')

    def _fiado(self, amount):
        return create_receivable(
            self.business, self.customer, Decimal(amount), timezone.localdate()
        )

    def test_payment_settles_single_open_receivable(self):
        receivable = self._fiado('30.00')
        register_customer_payment(self.customer, self.user, Decimal('30.00'), 'dinheiro', timezone.now())

        receivable.refresh_from_db()
        self.assertEqual(receivable.balance, Decimal('0.00'))
        self.assertEqual(receivable.status, 'paid')

    def test_payment_is_distributed_across_multiple_receivables_fifo(self):
        receivable_1 = self._fiado('20.00')
        receivable_2 = self._fiado('30.00')

        payments = register_customer_payment(
            self.customer, self.user, Decimal('25.00'), 'dinheiro', timezone.now()
        )

        receivable_1.refresh_from_db()
        receivable_2.refresh_from_db()

        self.assertEqual(receivable_1.balance, Decimal('0.00'))
        self.assertEqual(receivable_1.status, 'paid')
        self.assertEqual(receivable_2.balance, Decimal('25.00'))
        self.assertEqual(receivable_2.status, 'open')
        self.assertEqual(len(payments), 2)

    def test_payment_above_total_open_balance_is_rejected(self):
        self._fiado('10.00')
        with self.assertRaises(ValidationError):
            register_customer_payment(
                self.customer, self.user, Decimal('50.00'), 'dinheiro', timezone.now()
            )

    def test_payment_with_custom_date(self):
        self._fiado('15.00')
        custom_date = timezone.now()
        payments = register_customer_payment(
            self.customer, self.user, Decimal('15.00'), 'pix', custom_date
        )
        self.assertEqual(payments[0].paid_at, custom_date)
