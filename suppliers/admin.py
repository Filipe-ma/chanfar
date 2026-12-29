from django.contrib import admin

from .models import Supplier, SupplierOrder, SupplierOrderItem


class SupplierOrderItemInline(admin.TabularInline):
    model = SupplierOrderItem
    extra = 0


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("name", "company", "phone", "status")
    search_fields = ("name", "tax_id")


@admin.register(SupplierOrder)
class SupplierOrderAdmin(admin.ModelAdmin):
    list_display = ("id", "supplier", "company", "created_at")
    inlines = [SupplierOrderItemInline]
