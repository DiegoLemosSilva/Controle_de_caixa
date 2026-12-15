from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.businesses.models import Business, BusinessOwner

from apps.revenues.models import CardMachine, Revenue
from apps.revenues.services import cancel_revenue, create_revenue, paid_expenses_total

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


class PayableMonthSummaryTests(TestCase):
    """Card único "Resumo do mês": receita líquida, gastos e saldo."""

    def setUp(self):
        self.business = Business.objects.create(name='Empresa Teste')
        self.user = User.objects.create_user(username='dono', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.client.force_login(self.user)
        self.today = timezone.localdate()
        self.url = reverse('payables:payable_list')

    def _payable(self, amount, business=None, user=None):
        return Payable.objects.create(
            business=business or self.business, description='Conta',
            original_amount=Decimal(amount), due_date=self.today,
            created_by=user or self.user,
        )

    def _revenue(self, amount):
        return create_revenue(
            self.business, self.user, self.today, Revenue.METHOD_PIX, Decimal(amount),
        )

    def _get(self, **params):
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200)
        return response

    def test_summary_without_data_is_zeroed(self):
        context = self._get().context
        self.assertEqual(context['revenue_net'], Decimal('0.00'))
        self.assertEqual(context['expenses_total'], Decimal('0.00'))
        self.assertEqual(context['month_balance'], Decimal('0.00'))

    def test_positive_balance_is_net_revenue_minus_expenses(self):
        self._revenue('1000.00')
        mark_payable_as_paid(self._payable('100.00'), self.user)
        self._payable('50.00')
        response = self._get()
        context = response.context
        self.assertEqual(context['revenue_net'], Decimal('1000.00'))
        self.assertEqual(context['paid_total'], Decimal('100.00'))
        self.assertEqual(context['pending_total'], Decimal('50.00'))
        self.assertEqual(context['expenses_total'], Decimal('150.00'))
        self.assertEqual(context['month_balance'], Decimal('850.00'))
        self.assertContains(response, 'payable-summary--positive')

    def test_negative_balance_is_flagged(self):
        self._revenue('100.00')
        self._payable('300.00')
        response = self._get()
        self.assertEqual(response.context['month_balance'], Decimal('-200.00'))
        self.assertContains(response, 'payable-summary--negative')

    def test_cancelled_revenue_and_cancelled_payable_are_ignored(self):
        self._revenue('500.00')
        cancel_revenue(self._revenue('700.00'), self.user)
        cancelled_payable = self._payable('400.00')
        Payable.objects.filter(pk=cancelled_payable.pk).update(status=Payable.STATUS_CANCELLED)
        context = self._get().context
        self.assertEqual(context['revenue_net'], Decimal('500.00'))
        self.assertEqual(context['expenses_total'], Decimal('0.00'))
        self.assertEqual(context['month_balance'], Decimal('500.00'))

    def test_revenue_uses_net_amount_after_fees(self):
        machine = CardMachine.objects.create(
            business=self.business, name='Maq',
            debit_rate=Decimal('2.00'), credit_rate=Decimal('4.00'),
        )
        create_revenue(
            self.business, self.user, self.today, Revenue.METHOD_CREDIT,
            Decimal('100.00'), machine=machine,
        )
        context = self._get().context
        self.assertEqual(context['revenue_gross'], Decimal('100.00'))
        self.assertEqual(context['revenue_fee'], Decimal('4.00'))
        self.assertEqual(context['revenue_net'], Decimal('96.00'))

    def test_summary_does_not_leak_other_business_data(self):
        other = Business.objects.create(name='Outra')
        other_user = User.objects.create_user(username='outro2', password='senha12345')
        BusinessOwner.objects.create(user=other_user, business=other)
        create_revenue(other, other_user, self.today, Revenue.METHOD_PIX, Decimal('999.00'))
        self._payable('888.00', business=other, user=other_user)
        context = self._get().context
        self.assertEqual(context['revenue_net'], Decimal('0.00'))
        self.assertEqual(context['expenses_total'], Decimal('0.00'))
        self.assertEqual(context['month_balance'], Decimal('0.00'))

    def test_summary_respects_selected_month(self):
        self._revenue('300.00')
        previous = self.today.replace(day=1) - timedelta(days=1)
        context = self._get(year=previous.year, month=previous.month).context
        self.assertEqual(context['revenue_net'], Decimal('0.00'))
