from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('revenues', '0003_revenue_receipt_status')]

    operations = [
        migrations.AddField(
            model_name='revenueseries',
            name='method',
            field=models.CharField(blank=True, choices=[('dinheiro', 'Dinheiro'), ('pix', 'Pix'), ('debito', 'Cartão de débito'), ('credito', 'Cartão de crédito')], max_length=20, verbose_name='Forma de recebimento'),
        ),
        migrations.AddField(
            model_name='revenueseries',
            name='machine',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='revenue_series', to='revenues.cardmachine'),
        ),
        migrations.AddField(
            model_name='revenueseries',
            name='fee_rate',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True, verbose_name='Taxa aplicada (%)'),
        ),
        migrations.AddField(
            model_name='scheduledrevenue',
            name='method',
            field=models.CharField(blank=True, choices=[('dinheiro', 'Dinheiro'), ('pix', 'Pix'), ('debito', 'Cartão de débito'), ('credito', 'Cartão de crédito')], max_length=20, verbose_name='Forma de recebimento'),
        ),
        migrations.AddField(
            model_name='scheduledrevenue',
            name='machine',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='scheduled_revenues', to='revenues.cardmachine'),
        ),
        migrations.AddField(
            model_name='scheduledrevenue',
            name='fee_rate',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=5, null=True, verbose_name='Taxa aplicada (%)'),
        ),
    ]
