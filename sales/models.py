from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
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
    is_reseller = models.BooleanField("Venda a revendedor", default=False)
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


class OnlineOrder(models.Model):
    NETWORK_CHOICES = [("whatsapp", "WhatsApp"), ("facebook", "Facebook"), ("instagram", "Instagram"),
                       ("tiktok", "TikTok"), ("website", "Website"), ("other", "Outra")]

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="online_orders")
    customer_name = models.CharField("Quem fez a encomenda", max_length=120)
    customer_phone = models.CharField("Telefone", max_length=32, blank=True)
    description = models.TextField("Descrição")
    social_network = models.CharField("Rede social", max_length=12, choices=NETWORK_CHOICES, default="whatsapp")
    is_paid = models.BooleanField("Pago", default=False)
    resolved = models.BooleanField("Resolvido", default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Encomenda #{self.pk} - {self.customer_name}"


class Quotation(models.Model):
    STATUS_CHOICES = [("open", "Em aberto"), ("accepted", "Aceite"), ("rejected", "Recusada")]

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="quotations")
    customer_name = models.CharField("Cliente", max_length=120)
    customer_phone = models.CharField("Telefone", max_length=32, blank=True)
    valid_until = models.DateField("Válida até", null=True, blank=True)
    notes = models.TextField("Observações", blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="open")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Cotação #{self.pk} - {self.customer_name}"


class QuotationItem(models.Model):
    quotation = models.ForeignKey(Quotation, on_delete=models.CASCADE, related_name="items")
    description = models.CharField("Artigo", max_length=200)
    qty = models.PositiveIntegerField("Quantidade")
    unit_price = models.DecimalField("Preço unitário", max_digits=12, decimal_places=2)

    class Meta:
        ordering = ["id"]


class SyncReceipt(models.Model):
    """Marca um pedido já processado, para que o reenvio (rede lenta/offline) não duplique."""

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=120)
    object_id = models.PositiveBigIntegerField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("company", "key")


class Offer(models.Model):
    """Artigo ou serviço anunciado pela loja no marketplace."""
    TYPE_CHOICES = [("surplus", "Desapego"), ("liquidation", "Liquidação"), ("new_stock", "Stock novo"),
                    ("wholesale", "Atacado"), ("service", "Serviço")]

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="+")
    title = models.CharField("Título", max_length=120)
    offer_type = models.CharField("Tipo", max_length=16, choices=TYPE_CHOICES, default="new_stock")
    description = models.TextField("Descrição", blank=True)
    price = models.DecimalField("Preço", max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    quantity = models.PositiveIntegerField("Quantidade", default=1)
    contact = models.CharField("Contacto", max_length=64, blank=True)
    active = models.BooleanField("Disponível", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.title
