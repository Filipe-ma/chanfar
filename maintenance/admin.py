from django.contrib import admin

from .models import MaintenanceRecord


@admin.register(MaintenanceRecord)
class MaintenanceAdmin(admin.ModelAdmin):
    list_display = ("item", "company", "severity", "resolved", "refund_required", "refund_amount", "refunded_at")
    readonly_fields = ("refunded_at", "refunded_by")
