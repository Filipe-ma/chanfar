from django.contrib import admin

from .models import Department, Product, TaxCategory


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("barcode", "name", "company", "sales_price", "qty")
    list_filter = ("company", "department")
    search_fields = ("barcode", "name")


admin.site.register(Department)
admin.site.register(TaxCategory)
