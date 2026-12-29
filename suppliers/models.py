from django.conf import settings
from django.db import models


class Supplier(models.Model):
    STATUS_CHOICES = [("active", "Ativo"), ("inactive", "Inativo")]

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="suppliers")
    name = models.CharField("Nome", max_length=150)
    tax_id = models.CharField("NUIT", max_length=32, blank=True)
    contact_name = models.CharField("Pessoa de contacto", max_length=120, blank=True)
    phone = models.CharField("Telefone", max_length=32, blank=True)
    email = models.EmailField("E-mail", blank=True)
    address = models.CharField("Endereço", max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("company", "name")
        ordering = ["name"]

    def __str__(self):
        return self.name


class SupplierOrder(models.Model):
    """Pedido a enviar ao fornecedor (PDF ou texto)."""

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="supplier_orders")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="orders")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    notes = models.TextField("Observações", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Pedido #{self.pk} - {self.supplier}"


class SupplierOrderItem(models.Model):
    order = models.ForeignKey(SupplierOrder, on_delete=models.CASCADE, related_name="items")
    description = models.CharField("Artigo", max_length=200)
    qty = models.PositiveIntegerField("Quantidade")

    class Meta:
        ordering = ["id"]
