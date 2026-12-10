"""Testes das chaves estrangeiras compostas no PostgreSQL."""

from decimal import Decimal
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from apps.businesses.models import Business
from apps.customers.models import Customer
from apps.receivables.models import Receivable


@skipUnless(connection.vendor == 'postgresql', 'Constraints específicas do PostgreSQL.')
class TenantForeignKeyTests(TransactionTestCase):
    def setUp(self):
        self.a = Business.objects.create(name='Empresa A')
        self.b = Business.objects.create(name='Empresa B')
        self.user = get_user_model().objects.create_user(username='teste-fk')
        self.customer_a = Customer.objects.create(business=self.a, name='Cliente A')
        self.customer_b = Customer.objects.create(business=self.b, name='Cliente B')

    def make_receivable(self, business, customer):
        return Receivable.objects.create(
            business=business, customer=customer, date=timezone.localdate(),
            original_amount=Decimal('5.00'),
        )

    def test_cross_business_relationships_are_rejected(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.make_receivable(self.a, self.customer_b)

    def test_valid_relationships_are_allowed(self):
        with transaction.atomic():
            self.make_receivable(self.a, self.customer_a)
