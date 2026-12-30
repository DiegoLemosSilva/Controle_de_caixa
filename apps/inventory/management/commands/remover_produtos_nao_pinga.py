"""
Remove do banco os produtos ligados a tanques que não sejam a Pinga, junto com
os registros que dependem deles, e os tanques antigos.

Por padrão apenas simula (lista o que seria apagado). Use --confirmar para apagar.
Tudo ocorre em uma única transação: se algo falhar, nada é removido.

As Receitas nunca são tocadas. Itens de comanda dos produtos removidos são
apagados; o total da comanda e as Receitas geradas permanecem como estão.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.inventory.models import (
    Bottling,
    BulkMovement,
    BulkStock,
    Product,
    StockMovement,
)
from apps.inventory.services import DEFAULT_BULK_NAME
from apps.sales.models import TabItem


class Command(BaseCommand):
    help = (
        'Remove produtos ligados a tanques que não são a Pinga e os tanques antigos. '
        'Sem --confirmar, apenas simula.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--confirmar', action='store_true',
            help='Apaga de fato. Sem esta opção o comando só mostra o que seria apagado.',
        )

    def handle(self, *args, **options):
        confirm = options['confirmar']

        tanks = BulkStock.objects.exclude(name__iexact=DEFAULT_BULK_NAME)
        tank_ids = list(tanks.values_list('pk', flat=True))
        products = Product.objects.filter(bulk_stock_id__in=tank_ids)
        product_ids = list(products.values_list('pk', flat=True))

        tab_items = TabItem.objects.filter(product_id__in=product_ids)
        bottlings = Bottling.objects.filter(bulk_stock_id__in=tank_ids) | Bottling.objects.filter(
            product_id__in=product_ids
        )
        stock_movements = StockMovement.objects.filter(product_id__in=product_ids)
        bulk_movements = BulkMovement.objects.filter(bulk_stock_id__in=tank_ids)

        report = [
            ('Tanques fora da Pinga', tanks.count()),
            ('Produtos ligados a eles', products.count()),
            ('Itens de comanda desses produtos', tab_items.count()),
            ('Engarrafamentos', bottlings.distinct().count()),
            ('Movimentos de estoque de venda', stock_movements.count()),
            ('Movimentos de tanque', bulk_movements.count()),
        ]

        self.stdout.write('Tanques: ' + (', '.join(tanks.values_list('name', flat=True)) or '-'))
        self.stdout.write('Produtos: ' + (', '.join(products.values_list('name', flat=True)) or '-'))
        for label, total in report:
            self.stdout.write(f'  {label}: {total}')

        unlinked = Product.objects.filter(bulk_stock__isnull=True)
        if unlinked.exists():
            self.stdout.write(self.style.WARNING(
                'Aviso: há produtos sem tanque (não serão apagados): '
                + ', '.join(unlinked.values_list('name', flat=True))
            ))

        if not tank_ids:
            self.stdout.write(self.style.SUCCESS('Nada a remover.'))
            return

        if not confirm:
            self.stdout.write(self.style.WARNING(
                'Simulação: nada foi apagado. Execute com --confirmar para apagar.'
            ))
            return

        # QuerySet.delete() não chama Model.delete() (que é bloqueado de propósito
        # nos movimentos imutáveis); a ordem respeita as relações PROTECT.
        with transaction.atomic():
            tab_items.delete()
            Bottling.objects.filter(pk__in=list(bottlings.values_list('pk', flat=True))).delete()
            stock_movements.delete()
            bulk_movements.delete()
            products.delete()
            tanks.delete()

        self.stdout.write(self.style.SUCCESS('Remoção concluída.'))
