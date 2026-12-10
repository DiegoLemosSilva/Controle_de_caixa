from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.businesses.models import Business, BusinessOwner
from apps.customers.models import Customer
from apps.revenues.models import Revenue

from .models import Receivable
from .services import create_receivable, register_customer_payment, register_payment

User = get_user_model()


class ReceivablePaymentTests(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa Teste')
        self.user = User.objects.create_user(username='operador', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.customer = Customer.objects.create(business=self.business, name='Cliente Teste')
        self.receivable = create_receivable(
            self.business, self.customer, Decimal('40.00'), timezone.localdate(), 'Compras'
        )

    def test_create_receivable_stores_date_and_description(self):
        self.assertEqual(self.receivable.original_amount, Decimal('40.00'))
        self.assertEqual(self.receivable.description, 'Compras')
        self.assertEqual(self.receivable.status, Receivable.STATUS_OPEN)

    def test_create_receivable_rejects_invalid_amount(self):
        for value in ('0', '-5', 'abc'):
            with self.assertRaises(ValidationError):
                create_receivable(
                    self.business, self.customer, value, timezone.localdate()
                )

    def test_create_receivable_rejects_customer_from_other_business(self):
        other = Business.objects.create(name='Outra')
        foreign = Customer.objects.create(business=other, name='Estranho')
        with self.assertRaises(ValidationError):
            create_receivable(self.business, foreign, Decimal('10.00'), timezone.localdate())

    def test_partial_payment_reduces_balance(self):
        register_payment(self.receivable, self.user, Decimal('15.00'), 'dinheiro', timezone.now())
        self.receivable.refresh_from_db()
        self.assertEqual(self.receivable.balance, Decimal('25.00'))
        self.assertEqual(self.receivable.status, Receivable.STATUS_OPEN)

    def test_full_payment_marks_receivable_as_paid(self):
        register_payment(self.receivable, self.user, Decimal('40.00'), 'pix', timezone.now())
        self.receivable.refresh_from_db()
        self.assertEqual(self.receivable.balance, Decimal('0.00'))
        self.assertEqual(self.receivable.status, Receivable.STATUS_PAID)

    def test_payment_above_balance_is_rejected(self):
        with self.assertRaises(ValidationError):
            register_payment(
                self.receivable, self.user, Decimal('100.00'), 'dinheiro', timezone.now()
            )

    def test_payment_rechecks_status_of_stale_object(self):
        Receivable.objects.filter(pk=self.receivable.pk).update(status=Receivable.STATUS_CANCELLED)

        with self.assertRaises(ValidationError):
            register_payment(
                self.receivable, self.user, Decimal('10.00'), 'dinheiro', timezone.now()
            )

        self.assertFalse(self.receivable.payments.exists())

    def test_payment_does_not_create_revenue(self):
        register_payment(self.receivable, self.user, Decimal('10.00'), 'dinheiro', timezone.now())
        register_customer_payment(
            self.customer, self.user, Decimal('5.00'), 'pix', timezone.now()
        )
        self.assertFalse(Revenue.objects.filter(business=self.business).exists())

    def test_customer_payment_is_distributed_fifo(self):
        second = create_receivable(
            self.business, self.customer, Decimal('20.00'), timezone.localdate()
        )
        payments = register_customer_payment(
            self.customer, self.user, Decimal('50.00'), 'dinheiro', timezone.now()
        )
        self.assertEqual(len(payments), 2)
        self.receivable.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(self.receivable.status, Receivable.STATUS_PAID)
        self.assertEqual(second.balance, Decimal('10.00'))

    def test_customer_payment_above_total_is_rejected(self):
        with self.assertRaises(ValidationError):
            register_customer_payment(
                self.customer, self.user, Decimal('41.00'), 'dinheiro', timezone.now()
            )
