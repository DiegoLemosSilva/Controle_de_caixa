from django.db import migrations, models


def configure_projection(apps, schema_editor):
    template = apps.get_model('ai_assistant', 'AnalysisTemplate')
    template.objects.exclude(analysis_type='monthly_projection').update(is_active=False)
    template.objects.update_or_create(
        analysis_type='monthly_projection',
        defaults={
            'name': 'Projeção de receitas e gastos',
            'description': 'Estimativa diária e mensal baseada em datas anteriores equivalentes.',
            'prompt_template': (
                'Você é uma assistente financeira para pequenos comerciantes. '
                'Analise somente os dados calculados abaixo. Explique a projeção de '
                'receitas líquidas e gastos pagos, destacando os dias e as limitações. '
                'Não invente valores, não trate estimativas como resultados reais nem '
                'totais parciais como totais mensais. Não prometa precisão e informe '
                'que a análise não substitui aconselhamento financeiro profissional.\n\n{dados}'
            ),
            'is_active': True,
            'sort_order': 0,
        },
    )


class Migration(migrations.Migration):
    dependencies = [('ai_assistant', '0003_seed_analysis_templates')]

    operations = [
        migrations.AlterField(
            model_name='analysistemplate',
            name='analysis_type',
            field=models.CharField(
                choices=[
                    ('monthly_summary', 'Resumo do mês atual'),
                    ('month_comparison', 'Comparação com o mês anterior'),
                    ('expenses_increase', 'Despesas que aumentaram'),
                    ('plan_vs_actual', 'Planejado vs. Realizado'),
                    ('alerts', 'Alertas de vencidos e fiado'),
                    ('weekday_suggestion', 'Sugestão de planejamento por dia da semana'),
                    ('monthly_projection', 'Projeção de receitas e gastos'),
                ],
                max_length=30,
                unique=True,
                verbose_name='Tipo de análise',
            ),
        ),
        migrations.RunPython(configure_projection),
    ]
