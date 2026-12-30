from django.contrib import admin

from .models import Tab, TabItem, TabPayment


class TabItemInline(admin.TabularInline):
    model = TabItem
    extra = 0
    can_delete = False
    readonly_fields = [field.name for field in TabItem._meta.fields]

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Tab)
class TabAdmin(admin.ModelAdmin):
    """Comandas são auditáveis: o admin é somente leitura."""

    list_display = ('number', 'business', 'label', 'status', 'opened_by', 'created_at')
    list_filter = ('business', 'status')
    search_fields = ('label',)
    inlines = [TabItemInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TabPayment)
class TabPaymentAdmin(admin.ModelAdmin):
    list_display = ('tab', 'method', 'amount', 'revenue')
    list_filter = ('method',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
