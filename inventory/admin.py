from django.contrib import admin

from .models import Category, Product, TaxCategory


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("barcode", "name", "company", "sales_price", "qty")
    list_filter = ("company", "category")
    search_fields = ("barcode", "name")


admin.site.register(Category)
admin.site.register(TaxCategory)
