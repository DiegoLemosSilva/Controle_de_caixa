from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.businesses.models import Business
from apps.payables.models import Payable
from apps.revenues.models import CardMachine
from apps.revenues.services import create_revenue, cancel_revenue

from .projection import build_projection, build_projection_context


class ProjectionTests(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa A')
        self.other = Business.objects.create(name='Empresa B')
        self.user = get_user_model().objects.create_user(username='projecao')

    def expense(self, day, amount, status=Payable.STATUS_PAID, business=None):
        return Payable.objects.create(
            business=business or self.business, description='Teste',
            original_amount=Decimal(amount), due_date=day,
            created_by=self.user, status=status,
        )

    def revenue(self, day, amount, business=None):
        return create_revenue(business or self.business, self.user, day, 'pix', Decimal(amount))

    def test_three_matching_days_averages_and_exclusions(self):
        dates = [date(2025, 4, 10), date(2025, 7, 10), date(2026, 9, 10)]
        for day, value in zip(dates, ('100', '200', '300')):
            self.revenue(day, value)
        cancelled = self.revenue(dates[-1], '900')
        cancel_revenue(cancelled, self.user)
        self.revenue(dates[-1], '5000', self.other)
        for day, value in zip(dates, ('10', '20', '30')):
            self.expense(day, value)
        self.expense(dates[-1], '900', status=Payable.STATUS_CANCELLED)
        self.expense(dates[-1], '800', status=Payable.STATUS_PENDING)
        self.expense(dates[-1], '700', business=self.other)
        result = build_projection(self.business, 2026, 12, today=date(2026, 12, 10))
        day = result['days'][9]
        self.assertEqual([s['date'] for s in day['samples']], list(reversed(dates)))
        self.assertEqual(day['revenue'], Decimal('200.00'))
        self.assertEqual(day['expense'], Decimal('20.00'))

    def test_net_revenue_and_rounding_are_used(self):
        machine = CardMachine.objects.create(
            business=self.business, name='Maquininha',
            debit_rate=Decimal('1.00'), credit_rate=Decimal('1.00'),
        )
        for day, value in (
            (date(2025, 4, 10), '100.00'),
            (date(2025, 7, 10), '100.00'),
            (date(2026, 9, 10), '100.01'),
        ):
            create_revenue(self.business, self.user, day, 'credito', Decimal(value), machine=machine)
        day = build_projection(self.business, 2026, 12, today=date(2026, 12, 10))['days'][9]
        self.assertEqual(day['revenue'], Decimal('99.00'))
        self.assertEqual(day['samples'][0]['revenue'], Decimal('99.01'))

    def test_days_without_movements_are_zero_within_existing_history(self):
        self.revenue(date(2025, 1, 1), '1')
        self.revenue(date(2026, 9, 10), '90')
        day = build_projection(self.business, 2026, 12, today=date(2026, 12, 10))['days'][9]
        self.assertEqual(len(day['samples']), 3)
        self.assertEqual(day['revenue'], Decimal('30.00'))

    def test_cutoff_excludes_today_for_future_projection(self):
        self.revenue(date(2026, 9, 10), '99')
        day = build_projection(self.business, 2026, 12, today=date(2026, 9, 10))['days'][9]
        self.assertEqual(day['samples'], [])

    def test_empty_history_uses_zero_and_preserves_no_data_warning(self):
        result = build_projection(self.business, 2026, 12, today=date(2026, 12, 10))
        self.assertTrue(all(
            day['revenue'] == Decimal('0.00')
            and day['expense'] == Decimal('0.00')
            and not day['samples']
            for day in result['days']
        ))
        self.assertIn('Total mensal indisponível', build_projection_context(self.business, 2026, 12))

    def test_current_day_and_projected_month_are_excluded(self):
        self.revenue(date(2026, 12, 10), '10')
        result = build_projection(self.business, 2026, 12, today=date(2026, 12, 11))
        self.assertIsNone(result['first'])

    def test_leap_day_and_long_history(self):
        self.revenue(date(2000, 1, 1), '1')
        result = build_projection(self.business, 2028, 2, today=date(2027, 1, 1))
        self.assertEqual(len(result['days']), 29)
        for sample in result['days'][28]['samples']:
            self.assertEqual(sample['date'].day, 29)
            self.assertEqual(sample['date'].weekday(), date(2028, 2, 29).weekday())
