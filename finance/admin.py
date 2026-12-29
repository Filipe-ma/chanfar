from django.contrib import admin

from .models import CashSession, InventoryCount, Payable, SaleReturn

for model in (CashSession, Payable, SaleReturn, InventoryCount):
    admin.site.register(model)
