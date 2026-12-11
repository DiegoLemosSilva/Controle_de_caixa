from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.businesses.models import Business, BusinessOwner

from apps.revenues.services import paid_expenses_total

from .models import Payable, PayableSeries
from .services import mark_payable_as_paid, reopen_payable

User = get_user_model()


class PayableStatusTests(TestCase):
    """Uma conta só pode estar paga ou não paga (sem pagamento parcial)."""

    def setUp(self):
        self.business = Business.objects.create(name='Empresa Teste')
        self.user = User.objects.create_user(username='operador', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)

        self.payable = Payable.objects.create(
            business=self.business,
            description='Fornecedor X',
            original_amount=Decimal('200.00'),
            due_date=timezone.localdate(),
            created_by=self.user,
        )

    def test_new_payable_is_not_paid(self):
        self.assertEqual(self.payable.status, Payable.STATUS_PENDING)
        self.assertEqual(self.payable.paid_amount, 0)
        self.assertEqual(self.payable.balance, Decimal('200.00'))

    def test_mark_as_paid(self):
        mark_payable_as_paid(self.payable, self.user)
        self.payable.refresh_from_db()
        self.assertEqual(self.payable.status, Payable.STATUS_PAID)
        self.assertEqual(self.payable.paid_amount, Decimal('200.00'))
        self.assertEqual(self.payable.balance, Decimal('0.00'))

    def test_mark_as_paid_twice_is_rejected(self):
        mark_payable_as_paid(self.payable, self.user)
        with self.assertRaises(ValidationError):
            mark_payable_as_paid(self.payable, self.user)

    def test_cancelled_payable_cannot_be_paid_even_if_object_is_stale(self):
        Payable.objects.filter(pk=self.payable.pk).update(status=Payable.STATUS_CANCELLED)
        with self.assertRaises(ValidationError):
            mark_payable_as_paid(self.payable, self.user)

    def test_reopen_returns_to_not_paid(self):
        mark_payable_as_paid(self.payable, self.user)
        reopen_payable(self.payable)
        self.payable.refresh_from_db()
        self.assertEqual(self.payable.status, Payable.STATUS_PENDING)
        self.assertEqual(self.payable.balance, Decimal('200.00'))


class PayableEditAmountTests(TestCase):
    """Edição do valor de uma conta."""

    def setUp(self):
        self.business = Business.objects.create(name='Empresa Teste')
        self.user = User.objects.create_user(username='gerente', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.client.force_login(self.user)
        self.payable = Payable.objects.create(
            business=self.business, description='Luz',
            original_amount=Decimal('200.00'), due_date=timezone.localdate(),
            created_by=self.user,
        )
        self.url = reverse('payables:payable_update', args=[self.payable.pk])

    def _post(self, amount):
        return self.client.post(self.url, {
            'description': 'Luz', 'supplier_name': '',
            'original_amount': amount, 'due_date': self.payable.due_date.isoformat(),
        })

    def test_edit_form_shows_amount_field(self):
        response = self.client.get(self.url)
        self.assertContains(response, 'name="original_amount"')

    def test_amount_can_be_changed(self):
        response = self._post('250.50')
        self.assertRedirects(response, reverse('payables:payable_list'))
        self.payable.refresh_from_db()
        self.assertEqual(self.payable.original_amount, Decimal('250.50'))

    def test_zero_or_negative_amount_is_rejected(self):
        for value in ('0', '-10'):
            with self.subTest(value=value):
                response = self._post(value)
                self.assertEqual(response.status_code, 200)
                self.payable.refresh_from_db()
                self.assertEqual(self.payable.original_amount, Decimal('200.00'))

    def test_changing_amount_of_paid_payable_updates_expense_total(self):
        mark_payable_as_paid(self.payable, self.user)
        day = self.payable.due_date
        self.assertEqual(paid_expenses_total(self.business, day, day), Decimal('200.00'))
        self._post('300.00')
        self.assertEqual(paid_expenses_total(self.business, day, day), Decimal('300.00'))

    def test_changing_amount_of_series_occurrence_detaches_it(self):
        series = PayableSeries.objects.create(
            business=self.business, kind=PayableSeries.KIND_FIXED,
            description='Internet', amount=Decimal('100.00'),
            day_of_month=5, created_by=self.user,
        )
        occurrence = Payable.objects.create(
            business=self.business, description='Internet',
            original_amount=Decimal('100.00'), due_date=timezone.localdate(),
            created_by=self.user, series=series,
        )
        self.client.post(reverse('payables:payable_update', args=[occurrence.pk]), {
            'description': 'Internet', 'supplier_name': '',
            'original_amount': '150.00', 'due_date': occurrence.due_date.isoformat(),
        })
        occurrence.refresh_from_db()
        series.refresh_from_db()
        self.assertEqual(occurrence.original_amount, Decimal('150.00'))
        self.assertTrue(occurrence.detached_from_series)
        self.assertEqual(series.amount, Decimal('100.00'))

    def test_cannot_edit_other_business_payable(self):
        other = Business.objects.create(name='Outra')
        other_user = User.objects.create_user(username='outro', password='senha12345')
        BusinessOwner.objects.create(user=other_user, business=other)
        self.client.force_login(other_user)
        response = self._post('999.00')
        self.assertEqual(response.status_code, 404)
        self.payable.refresh_from_db()
        self.assertEqual(self.payable.original_amount, Decimal('200.00'))
