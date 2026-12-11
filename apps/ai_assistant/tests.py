from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.businesses.models import Business, BusinessOwner

from .models import AIInteraction, AnalysisTemplate
from .services import _build_context_weekday_suggestion, ask, generate_prompt

User = get_user_model()


class AIAssistantFailureHandlingTests(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa Teste')
        self.user = User.objects.create_user(username='operador', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)

    @patch('apps.ai_assistant.services.settings')
    def test_ask_raises_when_disabled(self, mock_settings):
        mock_settings.GEMINI_ENABLED = False
        mock_settings.GEMINI_API_KEY = ''
        from .services import GeminiUnavailableError
        with self.assertRaises(GeminiUnavailableError):
            ask(self.business, self.user, 'Pergunta de teste')

    @patch('django.db.close_old_connections')
    @patch('apps.ai_assistant.services._call_gemini', return_value='Resposta fictícia')
    @patch('apps.ai_assistant.services.is_ai_enabled', return_value=True)
    def test_ask_preserves_active_transaction(self, _mock_enabled, _mock_call, mock_close):
        answer = ask(self.business, self.user, 'Pergunta de teste')
        self.assertEqual(answer, 'Resposta fictícia')
        mock_close.assert_not_called()
        self.assertTrue(AIInteraction.objects.filter(business=self.business, success=True).exists())

    @patch('apps.ai_assistant.services._call_gemini')
    @patch('apps.ai_assistant.services.is_ai_enabled', return_value=True)
    def test_api_failure_is_logged_and_does_not_raise(self, _mock_enabled, mock_call):
        mock_call.side_effect = Exception('Timeout simulado da API')
        answer = ask(self.business, self.user, 'Pergunta de teste')
        self.assertIn('Não foi possível obter uma resposta', answer)
        interaction = AIInteraction.objects.get(business=self.business)
        self.assertFalse(interaction.success)
        self.assertIn('Timeout simulado', interaction.error_message)


class GeneratePromptTests(TestCase):
    """Preserva os testes dos serviços legados, sem expô-los na interface."""

    def setUp(self):
        self.business = Business.objects.create(name='Empresa Teste')
        self.user = User.objects.create_user(username='operador', password='senha12345')
        BusinessOwner.objects.create(user=self.user, business=self.business)
        self.template = AnalysisTemplate.objects.get(
            analysis_type=AnalysisTemplate.TYPE_MONTHLY_SUMMARY
        )

    def test_generate_prompt_includes_rendered_data(self):
        prompt = generate_prompt(self.business, self.user, self.template)
        self.assertIn('Receitas (valor líquido', prompt)

    def test_generate_prompt_records_interaction_without_response(self):
        generate_prompt(self.business, self.user, self.template)
        interaction = AIInteraction.objects.get(
            business=self.business, analysis_type=self.template.analysis_type
        )
        self.assertTrue(interaction.success)
        self.assertEqual(interaction.response, '')
        self.assertIn('Receitas (valor líquido', interaction.prompt)

    def test_generate_prompt_does_not_call_external_api(self):
        with patch('apps.ai_assistant.services._call_gemini') as mock_call:
            generate_prompt(self.business, self.user, self.template)
            mock_call.assert_not_called()


class WeekdaySuggestionContextTests(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name='Empresa Nova')

    def test_warns_when_no_data_in_period(self):
        dados = _build_context_weekday_suggestion(self.business)
        self.assertIn('Aviso: não há receitas lançadas ou despesas pagas', dados)

    def test_includes_considered_period(self):
        dados = _build_context_weekday_suggestion(self.business)
        self.assertIn('Período considerado', dados)


class AnalysisTemplateSeededTests(TestCase):
    def test_all_initial_templates_exist(self):
        expected = [
            AnalysisTemplate.TYPE_MONTHLY_SUMMARY,
            AnalysisTemplate.TYPE_MONTH_COMPARISON,
            AnalysisTemplate.TYPE_EXPENSES_INCREASE,
            AnalysisTemplate.TYPE_PLAN_VS_ACTUAL,
            AnalysisTemplate.TYPE_ALERTS,
            AnalysisTemplate.TYPE_WEEKDAY_SUGGESTION,
        ]
        for analysis_type in expected:
            self.assertTrue(
                AnalysisTemplate.objects.filter(analysis_type=analysis_type).exists(),
                f'Template {analysis_type} não encontrado.',
            )

    def test_only_projection_is_active_by_default(self):
        self.assertEqual(
            list(AnalysisTemplate.objects.filter(is_active=True).values_list('analysis_type', flat=True)),
            [AnalysisTemplate.TYPE_MONTHLY_PROJECTION],
        )
