"""Testes das receitas a receber (fixa, semanal, parcelada e avulsa)."""

import calendar
from datetime import date, timedelta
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
    delete_series,
    ensure_series_occurrences,
    generate_fixed_occurrences,
    receive_scheduled,
    undo_received,
    update_scheduled,
    update_series_and_future_occurrences,
)
from .services import cancel_revenue, delete_revenue, totals

User = get_user_model()


def _add_month_start(day):
    """Primeiro dia do mês seguinte a `day`."""
    index = day.year * 12 + (day.month - 1) + 1
    year, month0 = divmod(index, 12)
    return date(year, month0 + 1, 1)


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


class OnDemandGenerationTests(ScheduledBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def _open_month(self, target):
        return self.client.get(
            reverse('revenues:dashboard'), {'year': target.year, 'month': target.month}
        )

    def _in_month(self, series, target):
        return series.occurrences.filter(
            due_date__year=target.year, due_date__month=target.month
        ).count()

    def test_weekly_series_is_generated_for_a_future_month(self):
        series = create_series(
            self.business, self.user, RevenueSeries.KIND_WEEKLY, 'Semanal',
            Decimal('100.00'), self.today, weekday=self.today.weekday(),
        )
        target = self.today + timedelta(days=150)
        self.assertEqual(self._in_month(series, target), 0)
        self.assertEqual(self._open_month(target).status_code, 200)
        self.assertGreaterEqual(self._in_month(series, target), 4)

    def test_fixed_series_is_generated_for_a_future_month(self):
        series = self.fixed_series()
        target = self.today + timedelta(days=180)
        self.assertEqual(self._in_month(series, target), 0)
        self._open_month(target)
        self.assertEqual(self._in_month(series, target), 1)

    def test_generation_is_capped_at_twenty_four_months_and_idempotent(self):
        series = create_series(
            self.business, self.user, RevenueSeries.KIND_WEEKLY, 'Semanal',
            Decimal('100.00'), self.today, weekday=self.today.weekday(),
        )
        far = self.today + timedelta(days=1100)
        self._open_month(far)
        index = self.today.year * 12 + (self.today.month - 1) + 24
        cap_year, cap_month0 = divmod(index, 12)
        cap_end = date(cap_year, cap_month0 + 1, calendar.monthrange(cap_year, cap_month0 + 1)[1])
        last = series.occurrences.order_by('-due_date').first().due_date
        self.assertLessEqual(last, cap_end)
        self.assertEqual(self._in_month(series, far), 0)
        count = series.occurrences.count()
        self._open_month(far)
        self.assertEqual(series.occurrences.count(), count)

    def test_paused_series_is_not_generated_for_future_month(self):
        series = self.fixed_series()
        cancel_future_occurrences(series)
        count = series.occurrences.count()
        self._open_month(self.today + timedelta(days=180))
        self.assertEqual(series.occurrences.count(), count)


class SeriesDeleteTests(ScheduledBase):
    def _cancelled_series_with_received(self):
        series = self.fixed_series()
        first = series.occurrences.order_by('due_date').first()
        revenue = receive_scheduled(first, self.user, Revenue.METHOD_PIX, received_date=self.today)
        cancel_future_occurrences(series)
        series.refresh_from_db()
        return series, revenue

    def test_active_series_cannot_be_deleted(self):
        series = self.fixed_series()
        with self.assertRaises(ValidationError):
            delete_series(series, self.user)
        series.refresh_from_db()
        self.assertIsNone(series.deleted_at)

    def test_delete_series_removes_only_cancelled_and_keeps_received(self):
        series, revenue = self._cancelled_series_with_received()
        self.assertEqual(self.month_totals()['net'], Decimal('800.00'))
        count = delete_series(series, self.user)
        self.assertEqual(count, 2)
        series.refresh_from_db()
        revenue.refresh_from_db()
        self.assertIsNotNone(series.deleted_at)
        self.assertEqual(series.deleted_by, self.user)
        self.assertFalse(revenue.is_cancelled)
        self.assertIsNone(revenue.deleted_at)
        received = series.occurrences.get(status=ScheduledRevenue.STATUS_RECEIVED)
        self.assertIsNone(received.deleted_at)
        self.assertEqual(series.occurrences.filter(deleted_at__isnull=False).count(), 2)
        self.assertEqual(self.month_totals()['net'], Decimal('800.00'))
        with self.assertRaises(ValidationError):
            delete_series(series, self.user)

    def test_delete_series_keeps_pending_occurrences(self):
        series = self.fixed_series()
        cancel_future_occurrences(series, from_date=_add_month_start(self.today))
        count = delete_series(series, self.user)
        self.assertEqual(count, 2)
        pending = series.occurrences.get(status=ScheduledRevenue.STATUS_PENDING)
        self.assertIsNone(pending.deleted_at)

    def test_cancel_series_from_month_keeps_previous_months(self):
        self.client.force_login(self.user)
        series = self.fixed_series()
        next_month = _add_month_start(self.today)
        url = reverse('revenues:scheduled_series_cancel', args=[series.pk])
        response = self.client.post(
            url, {'inline': '1', 'year': next_month.year, 'month': next_month.month}
        )
        self.assertEqual(response.status_code, 302)
        series.refresh_from_db()
        self.assertFalse(series.is_active)
        occurrences = list(series.occurrences.order_by('due_date'))
        before = [o.status for o in occurrences if o.due_date < next_month]
        after = [o.status for o in occurrences if o.due_date >= next_month]
        self.assertEqual(before, [ScheduledRevenue.STATUS_PENDING])
        self.assertEqual(after, [ScheduledRevenue.STATUS_CANCELLED] * 2)

    def test_deleted_series_is_not_regenerated(self):
        series, _ = self._cancelled_series_with_received()
        delete_series(series, self.user)
        ensure_series_occurrences(self.business, self.user, until=self.today + timedelta(days=300))
        self.assertEqual(series.occurrences.count(), 3)

    def test_delete_view_removes_series_from_dashboard(self):
        self.client.force_login(self.user)
        series, revenue = self._cancelled_series_with_received()
        url = reverse('revenues:scheduled_series_delete', args=[series.pk])
        params = {'year': self.today.year, 'month': self.today.month}
        response = self.client.get(reverse('revenues:dashboard'), params)
        self.assertContains(response, f'action="{url}"')
        response = self.client.post(url, {'inline': '1', **params})
        self.assertEqual(response.status_code, 302)
        series.refresh_from_db()
        self.assertIsNotNone(series.deleted_at)
        response = self.client.get(reverse('revenues:dashboard'), params)
        self.assertNotContains(response, f'action="{url}"')
        self.assertEqual(response.context['month_totals']['net'], Decimal('800.00'))

    def test_delete_view_blocks_other_business_operator_and_csrf(self):
        from django.test import Client

        series, _ = self._cancelled_series_with_received()
        url = reverse('revenues:scheduled_series_delete', args=[series.pk])

        other = Business.objects.create(name='Outra')
        other_user = User.objects.create_user(username='outra', password='senha12345')
        BusinessOwner.objects.create(user=other_user, business=other)
        self.client.force_login(other_user)
        self.assertEqual(self.client.post(url).status_code, 404)

        operator = User.objects.create_user(username='operador-serie', password='senha12345')
        BusinessOwner.objects.create(user=operator, business=self.business)
        operator.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        self.client.force_login(operator)
        self.assertEqual(self.client.post(url).status_code, 403)

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        self.assertEqual(csrf_client.post(url).status_code, 403)
        series.refresh_from_db()
        self.assertIsNone(series.deleted_at)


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

    def test_delete_only_cancelled_preserves_audit_and_series_dates(self):
        single = create_single_scheduled(
            self.business, self.user, 'Avulsa', Decimal('100.00'), self.today
        )
        delete_scheduled(single, self.user)
        single.refresh_from_db()
        self.assertEqual(single.status, ScheduledRevenue.STATUS_CANCELLED)
        self.assertIsNotNone(single.deleted_at)
        self.assertEqual(single.deleted_by, self.user)

        series = self.fixed_series()
        occurrence = series.occurrences.order_by('due_date').first()
        cancel_scheduled(occurrence)
        delete_scheduled(occurrence, self.user)
        generate_fixed_occurrences(series, self.user)
        self.assertEqual(series.occurrences.count(), 3)
        occurrence.refresh_from_db()
        self.assertIsNotNone(occurrence.deleted_at)

        received = create_single_scheduled(
            self.business, self.user, 'Recebida', Decimal('100.00'), self.today
        )
        receive_scheduled(received, self.user, Revenue.METHOD_PIX)
        with self.assertRaises(ValidationError):
            delete_scheduled(received, self.user)


    def test_delete_cancelled_received_occurrence_preserves_audit(self):
        series = self.fixed_series()
        occurrence = series.occurrences.order_by('due_date').first()
        revenue = receive_scheduled(occurrence, self.user, Revenue.METHOD_PIX, received_date=self.today)
        cancel_revenue(revenue, self.user)
        delete_revenue(revenue, self.user)
        occurrence.refresh_from_db()
        revenue.refresh_from_db()
        self.assertEqual(occurrence.status, ScheduledRevenue.STATUS_CANCELLED)
        self.assertIsNotNone(occurrence.deleted_at)
        self.assertEqual(occurrence.deleted_by, self.user)
        self.assertIsNotNone(revenue.deleted_at)
        self.assertEqual(revenue.deleted_by, self.user)
        self.assertEqual(self.month_totals()['net'], Decimal('0.00'))
        generate_fixed_occurrences(series, self.user)
        self.assertEqual(series.occurrences.count(), 3)


class ScheduledViewTests(ScheduledBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def _receive_data(self, amount='800.00'):
        return {
            'date': self.today.isoformat(), 'method': 'pix',
            'machine': '', 'gross_amount': amount,
        }

    def test_legacy_create_redirects_without_creating_records(self):
        response = self.client.post(reverse('revenues:scheduled_create'), {
            'mode': 'single', 'description': 'Avulsa', 'amount': '100.00',
            'due_date': self.today.isoformat(),
        })
        self.assertRedirects(response, reverse('revenues:dashboard'))
        self.assertFalse(ScheduledRevenue.objects.exists())

    def test_recurring_requires_pending_status(self):
        self.client.post(reverse('revenues:revenue_create'), {
            'repeat': 'fixed', 'description': 'Fixa', 'gross_amount': '200.00',
            'date': self.today.isoformat(), 'method': 'pix', 'receipt_state': 'received',
        })
        self.assertEqual(RevenueSeries.objects.count(), 0)

    def test_list_view_renders_and_generates_occurrences(self):
        self.fixed_series()
        response = self.client.get(reverse('revenues:scheduled_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Aluguel do ponto')
        self.assertContains(response, 'não entram nos totais')

    def test_legacy_receive_records_payment_details_before_day_confirmation(self):
        scheduled = self.fixed_series().occurrences.order_by('due_date').first()
        url = reverse('revenues:scheduled_receive', args=[scheduled.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, self._receive_data())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Revenue.objects.count(), 0)
        scheduled.refresh_from_db()
        self.assertEqual(scheduled.status, ScheduledRevenue.STATUS_PENDING)
        self.client.post(reverse('revenues:receive_day'), {'date': scheduled.due_date.isoformat()})
        self.assertEqual(Revenue.objects.count(), 1)
        self.assertEqual(self.month_totals()['net'], Decimal('800.00'))
        self.client.post(reverse('revenues:receive_day'), {'date': scheduled.due_date.isoformat()})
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
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Revenue.objects.count(), 0)
        self.client.post(reverse('revenues:receive_day'), {'date': self.today.isoformat()})
        self.assertEqual(Revenue.objects.count(), 1)

    def test_cancelled_occurrence_can_be_deleted_from_dashboard(self):
        series = self.fixed_series()
        occurrence = series.occurrences.order_by('due_date').first()
        cancel_scheduled(occurrence)
        dashboard = reverse('revenues:dashboard')
        params = {'year': occurrence.due_date.year, 'month': occurrence.due_date.month}
        response = self.client.get(dashboard, params)
        url = reverse('revenues:scheduled_delete', args=[occurrence.pk])
        self.assertContains(response, url)
        response = self.client.post(url, {'inline': '1', **params})
        self.assertEqual(response.status_code, 302)
        occurrence.refresh_from_db()
        self.assertEqual(occurrence.deleted_by, self.user)
        self.assertIsNotNone(occurrence.deleted_at)
        response = self.client.get(dashboard, params)
        self.assertNotContains(response, url)
        self.assertEqual(series.occurrences.count(), 3)

    def test_other_business_cannot_delete_cancelled_occurrence(self):
        occurrence = self.fixed_series().occurrences.first()
        cancel_scheduled(occurrence)
        other = Business.objects.create(name='Outra')
        other_user = User.objects.create_user(username='outra-empresa', password='senha12345')
        BusinessOwner.objects.create(user=other_user, business=other)
        self.client.force_login(other_user)
        response = self.client.post(reverse('revenues:scheduled_delete', args=[occurrence.pk]))
        self.assertEqual(response.status_code, 404)
        occurrence.refresh_from_db()
        self.assertIsNone(occurrence.deleted_at)

    def test_delete_cancelled_occurrence_requires_csrf_and_manager(self):
        occurrence = self.fixed_series().occurrences.first()
        cancel_scheduled(occurrence)
        url = reverse('revenues:scheduled_delete', args=[occurrence.pk])

        from django.test import Client
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        self.assertEqual(csrf_client.post(url).status_code, 403)

        operator = User.objects.create_user(username='operador-exclusao', password='senha12345')
        BusinessOwner.objects.create(user=operator, business=self.business)
        operator.groups.add(Group.objects.get_or_create(name=OPERATOR_GROUP_NAME)[0])
        self.client.force_login(operator)
        self.assertEqual(self.client.post(url).status_code, 403)
        occurrence.refresh_from_db()
        self.assertIsNone(occurrence.deleted_at)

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
