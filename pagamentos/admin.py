from django.contrib import admin

from portal.admin_utils import ImportedRecordAdmin

from .models import PaymentMonth


@admin.register(PaymentMonth)
class PaymentMonthAdmin(ImportedRecordAdmin):
    list_display = ('__str__', 'record_count', 'total', 'fetched_at', 'verified_at', 'failed_at')
    list_filter = ('year',)
