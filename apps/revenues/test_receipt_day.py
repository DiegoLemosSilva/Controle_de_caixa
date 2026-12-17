from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from apps.businesses.models import Business, BusinessOwner
from apps.businesses.services import OPERATOR_GROUP_NAME
from apps.revenues.models import CardMachine, RevenueSeries, ScheduledRevenue
from apps.revenues.series_services import (
    create_series, create_single_scheduled, undo_received, update_scheduled,
    update_series_and_future_occurrences,
)
from apps.revenues.services import cancel_revenue, create_revenue, receive_day, totals


class ReceiptDayTests(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa')
        self.other = Business.objects.create(name='Outra')
        self.user = get_user_model().objects.create_user(username='dono', password='senha')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.day = date(2026, 5, 10)
        self.machine = CardMachine.objects.create(
            business=self.business, name='Cartão', debit_rate=Decimal('1.50'),
            credit_rate=Decimal('3.50'),
        )

    def test_day_confirmation_preserves_fees_and_excludes_other_records(self):
        pix = create_revenue(self.business, self.user, self.day, 'pix', '50.00', is_received=False)
        card = create_revenue(
            self.business, self.user, self.day, 'credito', '100.00',
            machine=self.machine, is_received=False,
        )
        foreign = create_revenue(self.other, self.user, self.day, 'pix', '500.00', is_received=False)
        cancelled = create_revenue(self.business, self.user, self.day, 'pix', '200.00', is_received=False)
        cancel_revenue(cancelled, self.user)
        self.assertEqual(totals(self.business, self.day, self.day)['net'], Decimal('0.00'))
        self.machine.credit_rate = Decimal('9.00')
        self.machine.save()
        self.assertEqual(receive_day(self.business, self.user, self.day), 2)
        pix.refresh_from_db()
        card.refresh_from_db()
        foreign.refresh_from_db()
        cancelled.refresh_from_db()
        self.assertTrue(pix.is_received)
        self.assertTrue(card.is_received)
        self.assertEqual(card.fee_amount, Decimal('3.50'))
        self.assertEqual(card.received_by, self.user)
        self.assertIsNotNone(card.received_at)
        self.assertFalse(foreign.is_received)
        self.assertFalse(cancelled.is_received)
        self.assertEqual(totals(self.business, self.day, self.day)['net'], Decimal('146.50'))
        with self.assertRaises(ValidationError):
            receive_day(self.business, self.user, self.day)

    def test_legacy_pending_prevents_partial_day_confirmation(self):
        pending = create_revenue(self.business, self.user, self.day, 'pix', '10.00', is_received=False)
        create_single_scheduled(self.business, self.user, 'Antiga', '20.00', self.day)
        with self.assertRaises(ValidationError):
            receive_day(self.business, self.user, self.day)
        pending.refresh_from_db()
        self.assertFalse(pending.is_received)

    def test_dashboard_creation_and_confirmation(self):
        self.client.force_login(self.user)
        self.client.post(reverse('revenues:revenue_create'), {
            'date': self.day.isoformat(), 'method': 'pix', 'gross_amount': '25.00',
            'receipt_state': 'pending',
        })
        response = self.client.get(reverse('revenues:dashboard'), {'year': 2026, 'month': 5})
        self.assertContains(response, 'Confirmar receitas do dia')
        self.assertContains(response, '25,00')
        self.assertEqual(response.context['month_totals']['net'], Decimal('0.00'))
        self.client.post(reverse('revenues:receive_day'), {'date': self.day.isoformat()})
        self.assertEqual(totals(self.business, self.day, self.day)['net'], Decimal('25.00'))

    def test_recurring_card_and_single_are_confirmed_together(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('revenues:revenue_create'), {
            'date': self.day.isoformat(), 'method': 'credito',
            'machine': self.machine.pk, 'gross_amount': '100.00',
            'description': 'Mensalidade', 'receipt_state': 'pending', 'repeat': 'fixed',
        })
        self.assertEqual(response.status_code, 302)
        series = RevenueSeries.objects.get()
        occurrence = series.occurrences.get(due_date=self.day)
        self.assertEqual(occurrence.method, 'credito')
        self.assertEqual(occurrence.fee_rate, Decimal('3.50'))
        create_revenue(self.business, self.user, self.day, 'pix', '50', is_received=False)
        self.machine.credit_rate = Decimal('9.00')
        self.machine.save()
        self.assertEqual(receive_day(self.business, self.user, self.day), 2)
        occurrence.refresh_from_db()
        self.assertEqual(occurrence.status, ScheduledRevenue.STATUS_RECEIVED)
        self.assertEqual(occurrence.revenue.net_amount, Decimal('96.50'))
        self.assertEqual(totals(self.business, self.day, self.day)['net'], Decimal('146.50'))
        with self.assertRaises(ValidationError):
            receive_day(self.business, self.user, self.day)

    def test_legacy_payment_details_do_not_confirm_revenue(self):
        scheduled = create_single_scheduled(self.business, self.user, 'Antiga', '20.00', self.day)
        self.client.force_login(self.user)
        response = self.client.post(
            reverse('revenues:scheduled_payment_details', args=[scheduled.pk]),
            {'method': 'pix', 'machine': ''},
        )
        self.assertEqual(response.status_code, 302)
        scheduled.refresh_from_db()
        self.assertEqual(scheduled.status, ScheduledRevenue.STATUS_PENDING)
        self.assertEqual(totals(self.business, self.day, self.day)['net'], Decimal('0.00'))
        self.assertEqual(receive_day(self.business, self.user, self.day), 1)
        self.assertEqual(totals(self.business, self.day, self.day)['net'], Decimal('20.00'))

    def test_operator_cannot_create_a_recurring_revenue(self):
        self.user.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        self.client.force_login(self.user)
        response = self.client.post(reverse('revenues:revenue_create'), {
            'date': self.day.isoformat(), 'method': 'pix', 'gross_amount': '100.00',
            'description': 'Mensal', 'receipt_state': 'pending', 'repeat': 'fixed',
        })
        self.assertEqual(response.status_code, 403)
        self.assertFalse(RevenueSeries.objects.exists())

    def test_confirming_day_does_not_change_another_business(self):
        foreign = create_revenue(
            self.other, self.user, self.day, 'pix', '500.00', is_received=False
        )
        self.client.force_login(self.user)
        self.client.post(reverse('revenues:receive_day'), {'date': self.day.isoformat()})
        foreign.refresh_from_db()
        self.assertFalse(foreign.is_received)
        self.assertEqual(totals(self.other, self.day, self.day)['net'], Decimal('0.00'))

    def test_edit_rejects_amount_with_zero_net_without_changing_records(self):
        self.machine.credit_rate = Decimal('50.00')
        self.machine.save()
        series = create_series(
            self.business, self.user, 'fixed', 'Mensal', Decimal('1.00'),
            self.day, day_of_month=self.day.day, method='credito', machine=self.machine,
        )
        occurrence = series.occurrences.get(due_date=self.day)
        with self.assertRaises(ValidationError):
            update_scheduled(occurrence, 'Alterada', Decimal('0.01'), self.day)
        with self.assertRaises(ValidationError):
            update_series_and_future_occurrences(series, 'Alterada', Decimal('0.01'))
        occurrence.refresh_from_db()
        series.refresh_from_db()
        self.assertEqual(occurrence.expected_amount, Decimal('1.00'))
        self.assertEqual(series.amount, Decimal('1.00'))

    def test_invalid_card_form_preserves_entered_values_and_shows_error(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('revenues:revenue_create'), {
            'date': self.day.isoformat(), 'method': 'credito',
            'gross_amount': '123.45', 'description': 'Teste cartão',
            'receipt_state': 'pending',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Escolha a maquininha')
        self.assertContains(response, 'Teste cartão')
        self.assertEqual(response.context['year'], self.day.year)
        self.assertEqual(response.context['month'], self.day.month)
        self.assertEqual(totals(self.business, self.day, self.day)['net'], Decimal('0.00'))

    def test_confirmation_is_accounted_on_original_date(self):
        create_revenue(self.business, self.user, self.day, 'pix', '25.00', is_received=False)
        receive_day(self.business, self.user, self.day)
        self.assertEqual(totals(self.business, self.day, self.day)['net'], Decimal('25.00'))
        self.assertEqual(totals(self.business, date(2026, 6, 1), date(2026, 6, 30))['net'], Decimal('0.00'))

    def test_cancellation_updates_linked_scheduled_revenue(self):
        series = create_series(
            self.business, self.user, 'fixed', 'Mensal', Decimal('100.00'),
            self.day, day_of_month=self.day.day, method='pix',
        )
        occurrence = series.occurrences.get(due_date=self.day)
        receive_day(self.business, self.user, self.day)
        occurrence.refresh_from_db()
        revenue = occurrence.revenue
        cancel_revenue(revenue, self.user)
        occurrence.refresh_from_db()
        self.assertEqual(occurrence.status, ScheduledRevenue.STATUS_CANCELLED)
        self.assertEqual(occurrence.revenue_id, revenue.pk)
        self.assertEqual(totals(self.business, self.day, self.day)['net'], Decimal('0.00'))

    def test_undo_received_returns_occurrence_to_pending(self):
        series = create_series(
            self.business, self.user, 'fixed', 'Mensal', Decimal('100.00'),
            self.day, day_of_month=self.day.day, method='pix',
        )
        occurrence = series.occurrences.get(due_date=self.day)
        receive_day(self.business, self.user, self.day)
        occurrence.refresh_from_db()
        revenue = occurrence.revenue
        undo_received(occurrence, self.user)
        occurrence.refresh_from_db()
        revenue.refresh_from_db()
        self.assertEqual(occurrence.status, ScheduledRevenue.STATUS_PENDING)
        self.assertIsNone(occurrence.revenue_id)
        self.assertTrue(revenue.is_cancelled)
        self.assertEqual(totals(self.business, self.day, self.day)['net'], Decimal('0.00'))
        self.assertEqual(receive_day(self.business, self.user, self.day), 1)

    def test_recurring_rejects_machine_from_another_business(self):
        other_machine = CardMachine.objects.create(
            business=self.other, name='Outra máquina',
            debit_rate=Decimal('1.00'), credit_rate=Decimal('2.00'),
        )
        with self.assertRaises(ValidationError):
            create_series(
                self.business, self.user, 'fixed', 'Mensal', Decimal('100.00'),
                self.day, day_of_month=self.day.day, method='credito', machine=other_machine,
            )
        self.assertFalse(RevenueSeries.objects.exists())

    def test_confirmation_requires_csrf(self):
        create_revenue(self.business, self.user, self.day, 'pix', '10.00', is_received=False)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(reverse('revenues:receive_day'), {'date': self.day.isoformat()})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(totals(self.business, self.day, self.day)['net'], Decimal('0.00'))
