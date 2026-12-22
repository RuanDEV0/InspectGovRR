from django.contrib import admin

from portal.admin_utils import ImportedRecordAdmin

from .models import CreditorSnapshot, JobRun, SyncRun


@admin.register(CreditorSnapshot)
class CreditorSnapshotAdmin(ImportedRecordAdmin):
    exclude = ('identifier',)
    list_display = ('fiscal_year', 'unit', 'name', 'total_pago', 'quantidade_pagamentos', 'collected_at')
    list_filter = ('fiscal_year',)
    list_select_related = ('unit',)
    ordering = ('-fiscal_year', '-collected_at')


@admin.register(SyncRun)
class SyncRunAdmin(ImportedRecordAdmin):
    list_display = ('started_at', 'status', 'fiscal_year', 'nature_code', 'finished_at')
    list_filter = ('status', 'fiscal_year')
    ordering = ('-started_at',)


@admin.register(JobRun)
class JobRunAdmin(ImportedRecordAdmin):
    list_display = ('job', 'status', 'started_at', 'finished_at', 'error_type')
    list_filter = ('job', 'status')
