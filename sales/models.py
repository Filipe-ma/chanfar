from decimal import Decimal

from django.conf import settings
from django.db import models


class Sale(models.Model):
    PAYMENT_CHOICES = [("cash", "Dinheiro"), ("card", "Cartão"), ("mobile_money", "Mobile Money")]
    PAYMENT_STATUS_CHOICES = [("paid", "Pago"), ("pending", "Pendente"), ("failed", "Falhou"), ("refunded", "Reembolsado")]

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="sales")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sales")
    customer_phone = models.CharField(max_length=32, blank=True, help_text="Opcional - para enviar SMS de confirmação")
    payment_type = models.CharField(max_length=16, choices=PAYMENT_CHOICES, default="cash")
    # Estado do pagamento: vendas em dinheiro nascem "paid". Vendas pagas por
    # Debito Pay nascem "pending" (stock já reservado) e passam a "paid" quando
    # o pagamento é confirmado, ou "failed" (stock devolvido) se falhar/expirar.
    payment_status = models.CharField(max_length=10, choices=PAYMENT_STATUS_CHOICES, default="paid", db_index=True)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    invoice_number = models.CharField(max_length=32, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Venda #{self.id} - {self.total}"


class SaleItem(models.Model):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("inventory.Product", on_delete=models.PROTECT)
    barcode = models.CharField(max_length=32)
    name = models.CharField(max_length=125)
    qty = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    line_total = models.DecimalField(max_digits=12, decimal_places=2)
