from django.db import models


class Category(models.Model):
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=64)

    class Meta:
        unique_together = ("company", "name")
        ordering = ["name"]

    def __str__(self):
        return self.name


class TaxCategory(models.Model):
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="tax_categories")
    name = models.CharField(max_length=32)
    percentage = models.DecimalField(max_digits=6, decimal_places=3, default=0)

    class Meta:
        unique_together = ("company", "name")
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.percentage}%)"


class Product(models.Model):
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="products")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    tax_category = models.ForeignKey(TaxCategory, on_delete=models.PROTECT, related_name="products")
    barcode = models.CharField(max_length=32)
    name = models.CharField(max_length=125)
    sales_price = models.DecimalField(max_digits=10, decimal_places=2)
    reseller_price = models.DecimalField("Preço revendedor", max_digits=10, decimal_places=2, null=True, blank=True)
    cost_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    qty = models.IntegerField(default=0)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("company", "barcode")
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["company", "barcode"]), models.Index(fields=["company", "name"])]

    def __str__(self):
        return f"{self.barcode} - {self.name}"


class Warehouse(models.Model):
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="warehouses")
    name = models.CharField("Nome", max_length=100)
    address = models.CharField("Endereço", max_length=255, blank=True)

    class Meta:
        unique_together = ("company", "name")
        ordering = ["name"]

    def __str__(self):
        return self.name


class StockUnit(models.Model):
    """Uma unidade identificável (ex.: cada mesa): onde está e em que estado."""

    STATE_CHOICES = [("conserved", "Conservado"), ("stored", "Armazenado")]

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="stock_units")
    code = models.CharField("Código", max_length=40)
    name = models.CharField("Mesa / produto", max_length=150)
    warehouse = models.ForeignKey(Warehouse, null=True, blank=True, on_delete=models.PROTECT, related_name="units")
    location = models.CharField("Localização", max_length=150, blank=True)
    state = models.CharField("Estado", max_length=10, choices=STATE_CHOICES, default="stored")
    notes = models.TextField("Observações", blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("company", "code")
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.name}"
