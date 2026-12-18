from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from apps.businesses.models import Business, BusinessOwner

from .models import FinancialPlan
from .services import set_day_plan


class DayPlanTests(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa')
        self.other = Business.objects.create(name='Outra')
        self.user = get_user_model().objects.create_user(username='gerente', password='senha12345')
        other_user = get_user_model().objects.create_user(username='outro', password='senha12345')
        BusinessOwner.objects.create(business=self.business, user=self.user)
        BusinessOwner.objects.create(business=self.other, user=other_user)
        self.client.force_login(self.user)
        self.url = reverse('planning:set_day_plan')
        self.day = date(2024, 2, 5)

    def _post(self, **overrides):
        data = {
            'year': '2024', 'month': '2', 'view': 'daily', 'date': self.day.isoformat(),
            'revenue_amount': '150.00', 'expenses_amount': '40.00',
        }
        data.update(overrides)
        return self.client.post(self.url, data)

    def _amount(self, indicator, business=None):
        return FinancialPlan.objects.get(
            business=business or self.business, indicator=indicator, date=self.day
        ).planned_amount

    def test_saves_revenue_and_expenses_together(self):
        response = self._post()
        self.assertEqual(response.status_code, 302)
        self.assertIn('view=daily', response.url)
        self.assertEqual(self._amount(FinancialPlan.INDICATOR_REVENUE), Decimal('150.00'))
        self.assertEqual(self._amount(FinancialPlan.INDICATOR_PAID_EXPENSES), Decimal('40.00'))

    def test_overwrites_only_the_selected_day(self):
        other_day = date(2024, 2, 6)
        FinancialPlan.objects.create(
            business=self.business, indicator=FinancialPlan.INDICATOR_REVENUE,
            date=other_day, planned_amount=Decimal('9.00'),
        )
        self._post()
        self.assertEqual(
            FinancialPlan.objects.get(
                business=self.business, indicator=FinancialPlan.INDICATOR_REVENUE, date=other_day
            ).planned_amount,
            Decimal('9.00'),
        )

    def test_invalid_value_saves_nothing(self):
        self._post(expenses_amount='-1')
        self.assertFalse(FinancialPlan.objects.exists())

    def test_never_writes_to_other_business(self):
        self._post(business=self.other.pk)
        self.assertFalse(FinancialPlan.objects.filter(business=self.other).exists())

    def test_service_is_atomic(self):
        with self.assertRaises(Exception):
            set_day_plan(self.business, self.day, Decimal('10'), Decimal('-5'))
        self.assertFalse(FinancialPlan.objects.exists())

    def test_requires_login_post_and_csrf(self):
        self.assertEqual(Client().post(self.url, {}).status_code, 302)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        self.assertEqual(csrf_client.post(self.url, {}).status_code, 403)

    def test_daily_view_renders_cards_and_joint_sheet(self):
        FinancialPlan.objects.create(
            business=self.business, indicator=FinancialPlan.INDICATOR_REVENUE,
            date=self.day, planned_amount=Decimal('150.00'),
        )
        response = self.client.get(
            reverse('planning:plan_dashboard'), {'year': 2024, 'month': 2, 'view': 'daily'}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="pl-day js-edit-day-card')
        self.assertContains(response, 'id="editDaySheet"')
        self.assertContains(response, f'action="{self.url}"')
        self.assertContains(response, 'data-revenue-planned="150.00"')
        self.assertEqual(len(response.context['merged_rows']), 29)
        self.assertIn('revenue_progress', response.context['merged_rows'][0])

    def test_weekly_and_annual_views_do_not_render_day_sheet(self):
        for view in ('weekly', 'annual'):
            with self.subTest(view=view):
                response = self.client.get(
                    reverse('planning:plan_dashboard'), {'year': 2024, 'month': 2, 'view': view}
                )
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, 'editDaySheet')
