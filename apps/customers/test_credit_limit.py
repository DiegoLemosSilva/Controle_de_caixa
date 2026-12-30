from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.businesses.models import Business, BusinessOwner
from apps.receivables.services import create_receivable, register_customer_payment

from .forms import CustomerForm
from .models import Customer
from .services import credit_balances, projected_credit


class CustomerCreditTests(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa')
        self.other_business = Business.objects.create(name='Outra empresa')
        self.user = get_user_model().objects.create_user(username='cliente-teste', password='senha')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.customer = Customer.objects.create(
            business=self.business, name='Ana', credit_limit=Decimal('50.00')
        )
        self.other_customer = Customer.objects.create(
            business=self.other_business, name='Ana outra', credit_limit=Decimal('10.00')
        )
        self.client.force_login(self.user)

    def _fiado(self, customer, amount, business=None):
        return create_receivable(
            business or self.business, customer, Decimal(amount), timezone.localdate()
        )

    def test_optional_zero_and_negative_limit(self):
        base = {'name': 'Cliente', 'is_active': 'on'}
        self.assertTrue(CustomerForm({**base, 'credit_limit': ''}).is_valid())
        self.assertTrue(CustomerForm({**base, 'credit_limit': '0.00'}).is_valid())
        self.assertFalse(CustomerForm({**base, 'credit_limit': '-1.00'}).is_valid())

    def test_balances_and_total_exclude_other_business(self):
        self._fiado(self.customer, '50.00')
        self._fiado(self.other_customer, '8.00', self.other_business)
        register_customer_payment(self.customer, self.user, Decimal('20.00'), 'dinheiro', timezone.now())

        balances = credit_balances(self.business)
        self.assertEqual(balances[self.customer.pk]['open_balance'], Decimal('30.00'))
        self.assertEqual(projected_credit(self.customer, balances), Decimal('30.00'))
        self.assertNotIn(self.other_customer.pk, balances)
        response = self.client.get(reverse('receivables:fiado_list'), {'q': 'ANA'})
        self.assertEqual(response.context['total_open_credit'], Decimal('30.00'))
        self.assertEqual(list(response.context['customers']), [self.customer])
        self.assertNotContains(response, 'Ana outra')

    def test_list_total_is_not_limited_by_filter(self):
        other = Customer.objects.create(business=self.business, name='Bruno')
        self._fiado(self.customer, '20.00')
        self._fiado(other, '30.00')
        other.is_active = False
        other.save(update_fields=['is_active'])
        response = self.client.get(reverse('receivables:fiado_list'), {'q': 'Ana'})
        self.assertEqual(response.context['total_open_credit'], Decimal('50.00'))
        self.assertContains(response, 'R$ 20,00')
        self.assertNotContains(response, 'toggle-values-btn')
        self.assertNotContains(response, 'Bruno')

    def test_cancelled_receivable_does_not_count(self):
        receivable = self._fiado(self.customer, '20.00')
        receivable.status = receivable.STATUS_CANCELLED
        receivable.save(update_fields=['status'])
        self.assertNotIn(self.customer.pk, credit_balances(self.business))

    def test_receivable_above_limit_is_recorded_and_warned(self):
        response = self.client.post(
            reverse('receivables:fiado_account', args=[self.customer.pk]),
            {
                'add_receivable': '1', 'date': timezone.localdate().isoformat(),
                'amount': '60.00', 'description': 'Compras',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.customer.receivables.get().original_amount, Decimal('60.00'))
        self.assertTrue(any('limite de fiado' in str(message).lower()
                            for message in get_messages(response.wsgi_request)))

    def test_receivable_within_limit_is_not_warned(self):
        response = self.client.post(
            reverse('receivables:fiado_account', args=[self.customer.pk]),
            {
                'add_receivable': '1', 'date': timezone.localdate().isoformat(),
                'amount': '40.00',
            },
        )
        self.assertFalse(any('limite de fiado' in str(message).lower()
                             for message in get_messages(response.wsgi_request)))

    def test_other_business_customer_cannot_receive_receivable(self):
        response = self.client.post(
            reverse('receivables:fiado_account', args=[self.other_customer.pk]),
            {
                'add_receivable': '1', 'date': timezone.localdate().isoformat(),
                'amount': '5.00',
            },
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(self.other_customer.receivables.exists())
