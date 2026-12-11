import re
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from apps.businesses.models import Business, BusinessOwner
from apps.payables.models import Payable
from apps.revenues.services import create_revenue


class ProjectionViewTests(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa A')
        self.other = Business.objects.create(name='Empresa B')
        self.user = get_user_model().objects.create_user(username='gerente', password='senha123')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.client.force_login(self.user)
        self.url = reverse('ai_assistant:analysis_list')

    @patch('apps.ai_assistant.projection.timezone.localdate', return_value=date(2026, 12, 10))
    def test_month_and_values(self, mock_today):
        for d, value in ((date(2025, 4, 10), '100'), (date(2025, 7, 10), '200'), (date(2026, 9, 10), '300')):
            create_revenue(self.business, self.user, d, 'pix', Decimal(value))
        create_revenue(self.other, self.user, date(2026, 9, 10), 'pix', Decimal('9999'))
        response = self.client.get(self.url, {'month': '2026-12'})
        self.assertContains(response, 'Projeção de 12/2026')
        self.assertContains(response, '10/12/2026')
        self.assertContains(response, '10/09/2026')
        self.assertContains(response, '200,00')
        self.assertNotContains(response, '9.999,00')
        day = response.context['days'][9]
        self.assertEqual(day['revenue'], Decimal('200.00'))
        self.assertEqual(day['difference'], Decimal('200.00'))

    @patch('apps.ai_assistant.projection.timezone.localdate', return_value=date(2026, 12, 10))
    def test_historical_dates_and_values_are_visible_in_projected_row(self, mock_today):
        historical = [
            (date(2025, 4, 10), '100.00', '10.00'),
            (date(2025, 7, 10), '200.00', '20.00'),
            (date(2026, 9, 10), '300.00', '30.00'),
        ]
        for day, revenue, expense in historical:
            create_revenue(self.business, self.user, day, 'pix', Decimal(revenue))
            Payable.objects.create(
                business=self.business, description='Despesa teste',
                original_amount=Decimal(expense), due_date=day,
                created_by=self.user, status=Payable.STATUS_PAID,
            )
        response = self.client.get(self.url, {'month': '2026-12'})
        content = response.content.decode()
        match = re.search(r'<template id="proj-tpl-20261210">(.*?)</template>', content, re.DOTALL)
        self.assertIsNotNone(match)
        detail = match.group(1)
        for day, revenue, expense in historical:
            self.assertIn(day.strftime('%d/%m/%Y'), detail)
            self.assertIn(f'Receita líquida: R$ {revenue.replace(".", ",")}', detail)
            self.assertIn(f'Gastos pagos: R$ {expense.replace(".", ",")}', detail)
        self.assertIn('3/3 datas utilizadas', detail)
        self.assertContains(response, 'data-proj-day="proj-tpl-20261210"')
        self.assertNotContains(response, '<table')

    @patch('apps.ai_assistant.projection.timezone.localdate', return_value=date(2026, 12, 10))
    def test_summary_and_month_navigation(self, mock_today):
        create_revenue(self.business, self.user, date(2026, 9, 10), 'pix', Decimal('300'))
        response = self.client.get(self.url, {'month': '2026-12'})
        self.assertContains(response, 'Receita líquida estimada')
        self.assertContains(response, 'Resultado estimado')
        self.assertContains(response, 'dias com histórico')
        self.assertContains(response, 'href="?month=2026-11"')
        self.assertContains(response, 'href="?month=2027-01"')
        self.assertContains(response, 'js/ai_assistant/projection.js')
        self.assertContains(response, 'css/ai_assistant/projection.css')
        self.assertNotContains(response, 'echarts')
        self.assertEqual(response.context['difference_tone'], 'positive')

    def test_no_history(self):
        response = self.client.get(self.url, {'month': '2026-12'})
        self.assertContains(response, 'Não há histórico suficiente')
        self.assertContains(response, 'R$ 0,00 por falta de dados')
        self.assertNotContains(response, 'Total estimado')
        self.assertNotContains(response, 'data-proj-day=')
        self.assertNotContains(response, 'js/ai_assistant/projection.js')

    def test_invalid_month(self):
        response = self.client.get(self.url, {'month': '2026-99'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertNotContains(response, 'Projeção diária e datas históricas utilizadas')

    def test_requires_login_and_business(self):
        self.assertEqual(Client().get(self.url).status_code, 302)
        other_user = get_user_model().objects.create_user(username='semempresa', password='senha123')
        self.client.force_login(other_user)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    @patch('apps.ai_assistant.services._call_gemini')
    def test_no_ai_request_or_interaction(self, mock_call):
        from .models import AIInteraction
        self.client.get(self.url, {'month': '2026-12'})
        mock_call.assert_not_called()
        self.assertFalse(AIInteraction.objects.exists())
