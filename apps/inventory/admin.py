from django.contrib import admin

from .models import Bottling, BulkMovement, BulkStock, Product, StockMovement


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'business', 'code', 'unit', 'sale_price', 'is_active')
    list_filter = ('business', 'is_active')
    search_fields = ('name', 'code')


@admin.register(BulkStock)
class BulkStockAdmin(admin.ModelAdmin):
    list_display = ('name', 'business', 'is_active')
    list_filter = ('business', 'is_active')
    search_fields = ('name',)


class _ReadOnlyAdmin(admin.ModelAdmin):
    """Registros imutáveis/auditáveis: o admin é somente leitura."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(BulkMovement)
class BulkMovementAdmin(_ReadOnlyAdmin):
    list_display = ('created_at', 'business', 'bulk_stock', 'kind', 'quantity', 'created_by')
    list_filter = ('business', 'kind')
    search_fields = ('bulk_stock__name', 'reason')


@admin.register(Bottling)
class BottlingAdmin(_ReadOnlyAdmin):
    list_display = ('created_at', 'business', 'product', 'units', 'liters', 'undone_at')
    list_filter = ('business',)


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    """Movimentos são imutáveis: o admin é somente leitura."""

    list_display = ('created_at', 'business', 'product', 'kind', 'quantity', 'created_by')
    list_filter = ('business', 'kind')
    search_fields = ('product__name', 'reason')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
