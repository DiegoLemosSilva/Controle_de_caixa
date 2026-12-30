from django.db import migrations
from django.db.models import OuterRef, Subquery


def fill_unit_volume(apps, schema_editor):
    """Itens antigos recebem o volume atual do produto (melhor informação disponível)."""
    TabItem = apps.get_model('sales', 'TabItem')
    Product = apps.get_model('inventory', 'Product')
    volume = Product.objects.filter(pk=OuterRef('product_id')).values('bulk_volume')[:1]
    TabItem.objects.filter(unit_volume__isnull=True).update(unit_volume=Subquery(volume))


class Migration(migrations.Migration):

    dependencies = [
        ('sales', '0003_tabitem_unit_volume'),
        ('inventory', '0006_return_to_bulk_kinds'),
    ]

    operations = [
        migrations.RunPython(fill_unit_volume, migrations.RunPython.noop),
    ]
