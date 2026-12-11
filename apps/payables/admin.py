from django.contrib import admin

from .models import Payable, PayableSeries


@admin.register(Payable)
class PayableAdmin(admin.ModelAdmin):
    list_display = ('id', 'business', 'description', 'original_amount', 'due_date', 'status', 'series')
    list_filter = ('business', 'status')


@admin.register(PayableSeries)
class PayableSeriesAdmin(admin.ModelAdmin):
    list_display = ('id', 'business', 'description', 'kind', 'amount', 'is_active')
    list_filter = ('business', 'kind', 'is_active')
