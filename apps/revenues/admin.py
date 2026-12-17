from django.contrib import admin

from .models import CardMachine, Revenue


@admin.register(CardMachine)
class CardMachineAdmin(admin.ModelAdmin):
    list_display = ('name', 'business', 'debit_rate', 'credit_rate', 'is_active')
    list_filter = ('business', 'is_active')
    search_fields = ('name',)


@admin.register(Revenue)
class RevenueAdmin(admin.ModelAdmin):
    list_display = (
        'date', 'business', 'method', 'machine', 'gross_amount',
        'fee_amount', 'net_amount', 'status',
    )
    list_filter = ('business', 'method', 'status')
    date_hierarchy = 'date'
    readonly_fields = (
        'business', 'date', 'method', 'machine', 'gross_amount', 'fee_rate',
        'fee_amount', 'net_amount', 'status', 'is_received', 'received_at',
        'received_by', 'created_by', 'cancelled_at', 'cancelled_by',
    )

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
