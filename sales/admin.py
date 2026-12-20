from django.contrib import admin

from .models import Sale, SaleItem


class SaleItemInline(admin.TabularInline):
    model = SaleItem
    extra = 0


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ("id", "company", "user", "total", "payment_type", "created_at")
    list_filter = ("company", "payment_type")
    inlines = [SaleItemInline]
