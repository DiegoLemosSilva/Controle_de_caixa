from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.businesses.models import Business, BusinessOwner

from .deletion_services import delete_payable
from .models import Payable, PayableSeries, SuppressedOccurrence
from apps.revenues.services import paid_expenses_total
from .series_services import generate_fixed_occurrences, generate_weekly_occurrences
from .services import mark_payable_as_paid


class DeletionTests(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa A')
        self.user = get_user_model().objects.create_user(username='gerente', password='senha123')
        BusinessOwner.objects.create(business=self.business, user=self.user)
        self.client.force_login(self.user)

    def account(self, day=date(2026, 6, 10), series=None, **kwargs):
        return Payable.objects.create(
            business=self.business, description='Conta', original_amount=Decimal('100'),
            due_date=day, created_by=self.user, series=series, **kwargs,
        )

    def test_single_deletion_is_permanent_and_get_is_safe(self):
        item = self.account()
        url = reverse('payables:payable_delete', args=[item.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(Payable.objects.filter(pk=item.pk).exists())
        response = self.client.post(url, {'scope': 'single'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Payable.objects.filter(pk=item.pk).exists())

    def test_csrf_and_cross_business(self):
        item = self.account()
        url = reverse('payables:payable_delete', args=[item.pk])
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(url, {'scope': 'single'}).status_code, 403)
        other = Business.objects.create(name='Outra')
        user = get_user_model().objects.create_user(username='outro')
        BusinessOwner.objects.create(business=other, user=user)
        client = Client()
        client.force_login(user)
        self.assertEqual(client.post(url, {'scope': 'single'}).status_code, 404)
        self.assertTrue(Payable.objects.filter(pk=item.pk).exists())

    def test_delete_paid_account_removes_it_from_expenses(self):
        item = self.account()
        mark_payable_as_paid(item, self.user)
        day = item.due_date
        self.assertEqual(paid_expenses_total(self.business, day, day), Decimal('100'))

        delete_payable(self.business, item.pk, self.user, 'single')

        self.assertFalse(Payable.objects.filter(pk=item.pk).exists())
        self.assertEqual(paid_expenses_total(self.business, day, day), Decimal('0'))

    @patch('django.utils.timezone.localdate', return_value=date(2026, 6, 1))
    def test_single_fixed_deletion_never_regenerates(self, _today):
        series = PayableSeries.objects.create(
            business=self.business, created_by=self.user, description='Fixa',
            kind=PayableSeries.KIND_FIXED, amount=Decimal('100'), day_of_month=10,
        )
        generate_fixed_occurrences(series, self.user)
        item = series.payables.get(due_date=date(2026, 6, 10))
        delete_payable(self.business, item.pk, self.user, 'single')
        generate_fixed_occurrences(series, self.user)
        self.assertFalse(series.payables.filter(due_date=date(2026, 6, 10)).exists())
        self.assertTrue(SuppressedOccurrence.objects.filter(series=series, scheduled_date=date(2026, 6, 10)).exists())

    @patch('django.utils.timezone.localdate', return_value=date(2026, 6, 1))
    def test_series_deletion_from_month_preserves_earlier_occurrences(self, _today):
        series = PayableSeries.objects.create(
            business=self.business, created_by=self.user, description='Fixa',
            kind=PayableSeries.KIND_FIXED, amount=Decimal('100'), day_of_month=10,
        )
        generate_fixed_occurrences(series, self.user)
        selected = series.payables.get(due_date=date(2026, 7, 10))
        delete_payable(self.business, selected.pk, self.user, 'series')
        series.refresh_from_db()
        self.assertEqual(series.generation_end, date(2026, 7, 1))
        generate_fixed_occurrences(series, self.user)
        self.assertEqual(list(series.payables.values_list('due_date', flat=True)), [date(2026, 6, 10)])

    @patch('django.utils.timezone.localdate', return_value=date(2026, 6, 1))
    def test_edited_occurrence_does_not_regenerate_original_date(self, _today):
        series = PayableSeries.objects.create(
            business=self.business, created_by=self.user, description='Fixa',
            kind=PayableSeries.KIND_FIXED, amount=Decimal('100'), day_of_month=10,
        )
        generate_fixed_occurrences(series, self.user)
        item = series.payables.get(due_date=date(2026, 6, 10))
        item.due_date = date(2026, 6, 15)
        item.detached_from_series = True
        item.save()
        delete_payable(self.business, item.pk, self.user, 'single')
        generate_fixed_occurrences(series, self.user)
        self.assertFalse(series.payables.filter(scheduled_date=date(2026, 6, 10)).exists())

    def test_series_deletion_keeps_installments_before_month(self):
        series = PayableSeries.objects.create(
            business=self.business, created_by=self.user, description='Parcelada',
            kind=PayableSeries.KIND_INSTALLMENT, amount=Decimal('100'), total_installments=3,
        )
        earlier = self.account(date(2026, 6, 10), series=series)
        selected = self.account(date(2026, 7, 10), series=series)
        later = self.account(date(2026, 8, 10), series=series)
        delete_payable(self.business, selected.pk, self.user, 'series')
        self.assertTrue(Payable.objects.filter(pk=earlier.pk).exists())
        self.assertFalse(Payable.objects.filter(pk__in=[selected.pk, later.pk]).exists())

    def test_operator_cannot_delete(self):
        group, _ = Group.objects.get_or_create(name='Operador')
        self.user.groups.add(group)
        item = self.account()
        url = reverse('payables:payable_delete', args=[item.pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {'scope': 'single'}).status_code, 403)
        self.assertTrue(Payable.objects.filter(pk=item.pk).exists())

    def test_moved_occurrence_across_cutoff_blocks_series_deletion(self):
        series = PayableSeries.objects.create(
            business=self.business, created_by=self.user, description='Fixa',
            kind=PayableSeries.KIND_FIXED, amount=Decimal('100'), day_of_month=10,
        )
        earlier = self.account(
            date(2026, 6, 20), series=series, scheduled_date=date(2026, 7, 10),
            detached_from_series=True,
        )
        selected = self.account(
            date(2026, 7, 10), series=series, scheduled_date=date(2026, 8, 10),
            detached_from_series=True,
        )
        with self.assertRaises(ValidationError):
            delete_payable(self.business, selected.pk, self.user, 'series')
        self.assertEqual(series.payables.count(), 2)
        self.assertTrue(Payable.objects.filter(pk=earlier.pk).exists())

    @patch('django.utils.timezone.localdate', return_value=date(2026, 6, 1))
    def test_weekly_series_deletes_whole_month_and_future_only(self, _today):
        series = PayableSeries.objects.create(
            business=self.business, created_by=self.user, description='Semanal',
            kind=PayableSeries.KIND_WEEKLY, amount=Decimal('100'), weekday=0,
        )
        generate_weekly_occurrences(series, self.user)
        selected = series.payables.get(due_date=date(2026, 7, 13))
        delete_payable(self.business, selected.pk, self.user, 'series')
        generate_weekly_occurrences(series, self.user)
        self.assertTrue(series.payables.filter(due_date__month=6).exists())
        self.assertFalse(series.payables.filter(due_date__gte=date(2026, 7, 1)).exists())

    def test_series_with_paid_occurrence_is_deleted(self):
        series = PayableSeries.objects.create(
            business=self.business, created_by=self.user, description='Parcelada',
            kind=PayableSeries.KIND_INSTALLMENT, amount=Decimal('100'), total_installments=3,
        )
        first = self.account(date(2026, 6, 10), series=series, scheduled_date=date(2026, 6, 10))
        second = self.account(date(2026, 7, 10), series=series, scheduled_date=date(2026, 7, 10))
        mark_payable_as_paid(second, self.user)
        delete_payable(self.business, first.pk, self.user, 'series')
        self.assertEqual(series.payables.count(), 0)
        series.refresh_from_db()
        self.assertEqual(series.generation_end, date(2026, 6, 1))

    @patch('django.utils.timezone.localdate', return_value=date(2026, 6, 1))
    def test_weekly_single_is_not_regenerated(self, _today):
        series = PayableSeries.objects.create(
            business=self.business, created_by=self.user, description='Semanal',
            kind=PayableSeries.KIND_WEEKLY, amount=Decimal('100'), weekday=0,
        )
        generate_weekly_occurrences(series, self.user)
        item = series.payables.get(due_date=date(2026, 6, 1))
        delete_payable(self.business, item.pk, self.user, 'single')
        generate_weekly_occurrences(series, self.user)
        self.assertFalse(series.payables.filter(due_date=date(2026, 6, 1)).exists())
