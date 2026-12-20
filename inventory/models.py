from django.db import models


class Department(models.Model):
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="departments")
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
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="products")
    tax_category = models.ForeignKey(TaxCategory, on_delete=models.PROTECT, related_name="products")
    barcode = models.CharField(max_length=32)
    name = models.CharField(max_length=125)
    sales_price = models.DecimalField(max_digits=10, decimal_places=2)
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
