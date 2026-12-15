"""Testes das receitas a receber (fixa, semanal, parcelada e avulsa)."""

import calendar
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.businesses.models import Business, BusinessOwner
from apps.businesses.services import OPERATOR_GROUP_NAME

from .models import CardMachine, Revenue, RevenueSeries, ScheduledRevenue
from .series_services import (
    cancel_future_occurrences,
    cancel_scheduled,
    create_series,
    create_single_scheduled,
    delete_scheduled,
    ensure_series_occurrences,
    generate_fixed_occurrences,
    receive_scheduled,
    undo_received,
    update_scheduled,
    update_series_and_future_occurrences,
)
from .services import totals

User = get_user_model()


class ScheduledBase(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa Teste')
        self.user = User.objects.create_user(username='dono', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.today = timezone.localdate()

    def month_totals(self):
        start = self.today.replace(day=1)
        end = self.today.replace(day=calendar.monthrange(self.today.year, self.today.month)[1])
        return totals(self.business, start, end)

    def fixed_series(self):
        return create_series(
            self.business, self.user, RevenueSeries.KIND_FIXED, 'Aluguel do ponto',
            Decimal('800.00'), self.today, day_of_month=self.today.day,
        )


class SeriesGenerationTests(ScheduledBase):
    def test_fixed_series_generates_occurrences_without_duplicates(self):
        series = self.fixed_series()
        self.assertEqual(series.occurrences.count(), 3)
        generate_fixed_occurrences(series, self.user)
        ensure_series_occurrences(self.business, self.user)
        self.assertEqual(series.occurrences.count(), 3)

    def test_weekly_series_generates_eight_weeks(self):
        series = create_series(
            self.business, self.user, RevenueSeries.KIND_WEEKLY, 'Semanal',
            Decimal('100.00'), self.today, weekday=self.today.weekday(),
        )
        self.assertEqual(series.occurrences.count(), 8)
        ensure_series_occurrences(self.business, self.user)
        self.assertEqual(series.occurrences.count(), 8)

    def test_installment_series_generates_all_installments(self):
        series = create_series(
            self.business, self.user, RevenueSeries.KIND_INSTALLMENT, 'Venda parcelada',
            Decimal('50.00'), self.today, total_installments=6,
        )
        self.assertEqual(series.occurrences.count(), 6)
        self.assertEqual(
            sorted(series.occurrences.values_list('installment_number', flat=True)),
            [1, 2, 3, 4, 5, 6],
        )

    def test_invalid_series_is_rejected(self):
        with self.assertRaises(ValidationError):
            create_series(
                self.business, self.user, RevenueSeries.KIND_FIXED, 'x',
                Decimal('0'), self.today, day_of_month=5,
            )
        with self.assertRaises(ValidationError):
            create_series(
                self.business, self.user, RevenueSeries.KIND_FIXED, 'x',
                Decimal('10'), self.today,
            )

    def test_cancelled_occurrence_date_is_not_recreated(self):
        series = self.fixed_series()
        first = series.occurrences.order_by('due_date').first()
        cancel_scheduled(first)
        generate_fixed_occurrences(series, self.user)
        self.assertEqual(series.occurrences.count(), 3)

    def test_cancel_series_cancels_future_pending_and_pauses(self):
        series = self.fixed_series()
        count = cancel_future_occurrences(series)
        series.refresh_from_db()
        self.assertEqual(count, 3)
        self.assertFalse(series.is_active)
        self.assertFalse(series.occurrences.filter(status='pending').exists())


class ReceiveFlowTests(ScheduledBase):
    def test_scheduled_does_not_count_in_totals(self):
        create_single_scheduled(
            self.business, self.user, 'Previsto', Decimal('500.00'), self.today
        )
        self.fixed_series()
        self.assertEqual(self.month_totals()['net'], Decimal('0.00'))
        self.assertEqual(Revenue.objects.count(), 0)

    def test_receive_creates_revenue_and_counts_in_totals(self):
        scheduled = create_single_scheduled(
            self.business, self.user, 'Previsto', Decimal('500.00'), self.today
        )
        revenue = receive_scheduled(
            scheduled, self.user, Revenue.METHOD_PIX, received_date=self.today
        )
        scheduled.refresh_from_db()
        self.assertEqual(scheduled.status, ScheduledRevenue.STATUS_RECEIVED)
        self.assertEqual(scheduled.revenue, revenue)
        self.assertEqual(revenue.net_amount, Decimal('500.00'))
        self.assertEqual(self.month_totals()['net'], Decimal('500.00'))

    def test_receive_twice_is_rejected(self):
        scheduled = create_single_scheduled(
            self.business, self.user, 'Previsto', Decimal('500.00'), self.today
        )
        receive_scheduled(scheduled, self.user, Revenue.METHOD_CASH)
        with self.assertRaises(ValidationError):
            receive_scheduled(scheduled, self.user, Revenue.METHOD_CASH)
        self.assertEqual(Revenue.objects.count(), 1)

    def test_card_receive_uses_machine_rate_at_the_time(self):
        machine = CardMachine.objects.create(
            business=self.business, name='Maq',
            debit_rate=Decimal('2.00'), credit_rate=Decimal('4.00'),
        )
        scheduled = create_single_scheduled(
            self.business, self.user, 'Previsto', Decimal('100.00'), self.today
        )
        revenue = receive_scheduled(
            scheduled, self.user, Revenue.METHOD_CREDIT, machine=machine
        )
        machine.credit_rate = Decimal('9.00')
        machine.save()
        revenue.refresh_from_db()
        self.assertEqual(revenue.fee_amount, Decimal('4.00'))
        self.assertEqual(revenue.net_amount, Decimal('96.00'))

    def test_card_without_machine_fails_and_keeps_scheduled_pending(self):
        scheduled = create_single_scheduled(
            self.business, self.user, 'Previsto', Decimal('100.00'), self.today
        )
        with self.assertRaises(ValidationError):
            receive_scheduled(scheduled, self.user, Revenue.METHOD_DEBIT)
        scheduled.refresh_from_db()
        self.assertEqual(scheduled.status, ScheduledRevenue.STATUS_PENDING)
        self.assertEqual(Revenue.objects.count(), 0)

    def test_undo_cancels_revenue_and_returns_to_pending(self):
        scheduled = create_single_scheduled(
            self.business, self.user, 'Previsto', Decimal('500.00'), self.today
        )
        revenue = receive_scheduled(scheduled, self.user, Revenue.METHOD_PIX)
        undo_received(scheduled, self.user)
        scheduled.refresh_from_db()
        revenue.refresh_from_db()
        self.assertEqual(scheduled.status, ScheduledRevenue.STATUS_PENDING)
        self.assertIsNone(scheduled.revenue)
        self.assertTrue(revenue.is_cancelled)
        self.assertEqual(self.month_totals()['net'], Decimal('0.00'))
        # Pode receber de novo, gerando nova receita.
        receive_scheduled(scheduled, self.user, Revenue.METHOD_PIX)
        self.assertEqual(self.month_totals()['net'], Decimal('500.00'))

    def test_undo_pending_is_rejected(self):
        scheduled = create_single_scheduled(
            self.business, self.user, 'Previsto', Decimal('500.00'), self.today
        )
        with self.assertRaises(ValidationError):
            undo_received(scheduled, self.user)


class EditAndDeleteTests(ScheduledBase):
    def test_series_update_only_touches_future_pending_untouched_occurrences(self):
        series = self.fixed_series()
        o1, o2, o3 = series.occurrences.order_by('due_date')
        receive_scheduled(o1, self.user, Revenue.METHOD_PIX)
        update_scheduled(o2, 'Editada à mão', Decimal('900.00'), o2.due_date)
        count = update_series_and_future_occurrences(series, 'Aluguel novo', Decimal('850.00'))
        o1.refresh_from_db()
        o2.refresh_from_db()
        o3.refresh_from_db()
        self.assertEqual(count, 1)
        self.assertEqual(o1.expected_amount, Decimal('800.00'))
        self.assertEqual(o2.expected_amount, Decimal('900.00'))
        self.assertTrue(o2.detached_from_series)
        self.assertEqual(o3.expected_amount, Decimal('850.00'))

    def test_received_scheduled_cannot_be_edited_or_cancelled(self):
        scheduled = create_single_scheduled(
            self.business, self.user, 'Previsto', Decimal('100.00'), self.today
        )
        receive_scheduled(scheduled, self.user, Revenue.METHOD_PIX)
        with self.assertRaises(ValidationError):
            update_scheduled(scheduled, 'x', Decimal('10.00'), self.today)
        with self.assertRaises(ValidationError):
            cancel_scheduled(scheduled)

    def test_delete_single_works_but_series_and_received_are_rejected(self):
        single = create_single_scheduled(
            self.business, self.user, 'Avulsa', Decimal('100.00'), self.today
        )
        delete_scheduled(single)
        self.assertFalse(ScheduledRevenue.objects.filter(pk=single.pk).exists())

        occurrence = self.fixed_series().occurrences.first()
        with self.assertRaises(ValidationError):
            delete_scheduled(occurrence)

        received = create_single_scheduled(
            self.business, self.user, 'Recebida', Decimal('100.00'), self.today
        )
        receive_scheduled(received, self.user, Revenue.METHOD_PIX)
        with self.assertRaises(ValidationError):
            delete_scheduled(received)


class ScheduledViewTests(ScheduledBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def _receive_data(self, amount='800.00'):
        return {
            'date': self.today.isoformat(), 'method': 'pix',
            'machine': '', 'gross_amount': amount,
        }

    def test_create_single_and_fixed_via_form(self):
        url = reverse('revenues:scheduled_create')
        response = self.client.post(url, {
            'mode': 'single', 'description': 'Avulsa', 'amount': '100.00',
            'due_date': self.today.isoformat(),
        })
        self.assertRedirects(response, reverse('revenues:scheduled_list'))
        self.assertEqual(ScheduledRevenue.objects.filter(series__isnull=True).count(), 1)

        response = self.client.post(url, {
            'mode': 'fixed', 'description': 'Fixa', 'amount': '200.00',
            'due_date': self.today.isoformat(), 'day_of_month': str(self.today.day),
        })
        self.assertRedirects(response, reverse('revenues:scheduled_list'))
        self.assertEqual(RevenueSeries.objects.count(), 1)
        self.assertEqual(self.month_totals()['net'], Decimal('0.00'))

    def test_fixed_mode_requires_day_of_month(self):
        response = self.client.post(reverse('revenues:scheduled_create'), {
            'mode': 'fixed', 'description': 'Fixa', 'amount': '200.00',
            'due_date': self.today.isoformat(),
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(RevenueSeries.objects.count(), 0)

    def test_list_view_renders_and_generates_occurrences(self):
        self.fixed_series()
        response = self.client.get(reverse('revenues:scheduled_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Aluguel do ponto')
        self.assertContains(response, 'não entram nos totais')

    def test_receive_view_creates_revenue(self):
        scheduled = self.fixed_series().occurrences.order_by('due_date').first()
        url = reverse('revenues:scheduled_receive', args=[scheduled.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, self._receive_data())
        self.assertRedirects(response, reverse('revenues:scheduled_list'))
        self.assertEqual(Revenue.objects.count(), 1)
        self.assertEqual(self.month_totals()['net'], Decimal('800.00'))
        # Segundo envio é rejeitado: não duplica a receita.
        self.client.post(url, self._receive_data())
        self.assertEqual(Revenue.objects.count(), 1)

    def test_other_business_cannot_access_scheduled(self):
        scheduled = create_single_scheduled(
            self.business, self.user, 'Previsto', Decimal('100.00'), self.today
        )
        other = Business.objects.create(name='Outra')
        other_user = User.objects.create_user(username='outro', password='senha12345')
        BusinessOwner.objects.create(user=other_user, business=other)
        self.client.force_login(other_user)
        for name in ('scheduled_receive', 'scheduled_update'):
            response = self.client.get(reverse(f'revenues:{name}', args=[scheduled.pk]))
            self.assertEqual(response.status_code, 404)
        response = self.client.post(reverse('revenues:scheduled_cancel', args=[scheduled.pk]))
        self.assertEqual(response.status_code, 404)
        series = self.fixed_series()
        response = self.client.get(
            reverse('revenues:scheduled_series_detail', args=[series.pk])
        )
        self.assertEqual(response.status_code, 404)
        scheduled.refresh_from_db()
        self.assertEqual(scheduled.status, ScheduledRevenue.STATUS_PENDING)

    def test_operator_can_receive_but_not_manage(self):
        scheduled = create_single_scheduled(
            self.business, self.user, 'Previsto', Decimal('100.00'), self.today
        )
        operator = User.objects.create_user(username='operador', password='senha12345')
        BusinessOwner.objects.create(user=operator, business=self.business)
        operator.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        self.client.force_login(operator)

        self.assertEqual(self.client.get(reverse('revenues:scheduled_list')).status_code, 200)
        receive_url = reverse('revenues:scheduled_receive', args=[scheduled.pk])
        self.assertEqual(self.client.get(receive_url).status_code, 200)

        self.assertEqual(
            self.client.get(reverse('revenues:scheduled_create')).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse('revenues:scheduled_update', args=[scheduled.pk])).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(reverse('revenues:scheduled_cancel', args=[scheduled.pk])).status_code,
            403,
        )
        scheduled.refresh_from_db()
        self.assertEqual(scheduled.status, ScheduledRevenue.STATUS_PENDING)

        response = self.client.post(receive_url, self._receive_data('100.00'))
        self.assertRedirects(response, reverse('revenues:scheduled_list'))
        self.assertEqual(Revenue.objects.count(), 1)

    def test_csrf_is_enforced_on_receive(self):
        from django.test import Client

        scheduled = create_single_scheduled(
            self.business, self.user, 'Previsto', Decimal('100.00'), self.today
        )
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(
            reverse('revenues:scheduled_receive', args=[scheduled.pk]),
            self._receive_data('100.00'),
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Revenue.objects.count(), 0)
