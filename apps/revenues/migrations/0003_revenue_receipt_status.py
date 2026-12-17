from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('revenues', '0002_revenue_series_scheduled'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='revenue',
            name='is_received',
            field=models.BooleanField(default=True, verbose_name='Recebida'),
        ),
        migrations.AddField(
            model_name='revenue',
            name='received_at',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Confirmada em'),
        ),
        migrations.AddField(
            model_name='revenue',
            name='received_by',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name='revenues_confirmed', to=settings.AUTH_USER_MODEL,
                verbose_name='Confirmada por',
            ),
        ),
    ]
