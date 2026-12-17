"""Remove do banco os resquícios do módulo de IA (descontinuado).

Apaga as tabelas, as permissões, os tipos de conteúdo, o histórico do Admin
e o registro de migrações do antigo app `ai_assistant`. É segura em bancos
novos (nada a remover) e idempotente.
"""

from django.db import migrations

OLD_APP = 'ai_assistant'
OLD_TABLES = ('ai_assistant_aiinteraction', 'ai_assistant_analysistemplate')


def remove_ai_assistant(apps, schema_editor):
    LogEntry = apps.get_model('admin', 'LogEntry')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')

    LogEntry.objects.filter(content_type__app_label=OLD_APP).delete()
    Permission.objects.filter(content_type__app_label=OLD_APP).delete()
    ContentType.objects.filter(app_label=OLD_APP).delete()

    connection = schema_editor.connection
    suffix = ' CASCADE' if connection.vendor == 'postgresql' else ''
    quote = connection.ops.quote_name
    for table in OLD_TABLES:
        schema_editor.execute(f'DROP TABLE IF EXISTS {quote(table)}{suffix}')
    schema_editor.execute(
        f'DELETE FROM {quote("django_migrations")} WHERE {quote("app")} = %s', [OLD_APP]
    )


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0003_disable_application_rls'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('auth', '0001_initial'),
        ('admin', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(remove_ai_assistant, migrations.RunPython.noop),
    ]
