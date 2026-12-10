"""Testes da auditoria parcial antes da migração."""

from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TransactionTestCase
from django.utils import timezone

from apps.businesses.models import Business, BusinessOwner


class MigrationAuditTests(TransactionTestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa A')
        self.other = Business.objects.create(name='Empresa B')
        self.user = get_user_model().objects.create_user(username='auditoria')
        BusinessOwner.objects.create(user=self.user, business=self.business)

    def audit(self):
        output = StringIO()
        call_command('audit_database_migration', stdout=output, no_color=True)
        return output.getvalue()

    def test_clean_database(self):
        output = self.audit()
        self.assertIn('Nenhuma inconsistência encontrada', output)
        self.assertIn('verificações adicionais', output)
        self.assertIn('Recebíveis com cliente de outra empresa: 0', output)

    def test_clean_database_with_valid_receivable(self):
        from decimal import Decimal

        from apps.customers.models import Customer
        from apps.receivables.services import create_receivable

        customer = Customer.objects.create(business=self.business, name='Cliente')
        create_receivable(self.business, customer, Decimal('10.00'), timezone.localdate())
        self.assertIn('Nenhuma inconsistência encontrada', self.audit())
