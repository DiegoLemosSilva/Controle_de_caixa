from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('revenues', '0005_audit_deleted_revenues'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='revenueseries',
            name='deleted_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Excluída em'),
        ),
        migrations.AddField(
            model_name='revenueseries',
            name='deleted_by',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name='revenue_series_deleted', to=settings.AUTH_USER_MODEL,
                verbose_name='Excluída por',
            ),
        ),
    ]
