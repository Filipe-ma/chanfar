import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models


class PaymentMethod(models.TextChoices):
    MPESA = "mpesa", "M-Pesa"
    EMOLA = "emola", "e-Mola"
    MKESH = "mkesh", "mKesh"
    VISA_MC = "visa_mastercard", "Visa / Mastercard"
    PAYFAST = "payfast", "PayFast"


# Métodos que cobram por número de telefone (push USSD) vs. por redirecionamento
MOBILE_METHODS = (PaymentMethod.MPESA, PaymentMethod.EMOLA, PaymentMethod.MKESH)
REDIRECT_METHODS = (PaymentMethod.VISA_MC, PaymentMethod.PAYFAST)


class PaymentStatus(models.TextChoices):
    PENDING = "pending", "Pendente"
    SUCCESS = "success", "Confirmado"
    FAILED = "failed", "Falhou"
    EXPIRED = "expired", "Expirado"
    REFUNDED = "refunded", "Reembolsado"


class Payment(models.Model):
    """Pagamento de uma venda por Debito Pay. É criado ANTES de falar com o
    provedor (assim o webhook nunca chega a um pagamento inexistente)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="payments")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    sale = models.ForeignKey("sales.Sale", on_delete=models.SET_NULL, null=True, blank=True, related_name="payments")

    # ID do pagamento no Debito Pay (preenchido quando a API responde)
    payment_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    # Chave enviada no header X-Idempotency-Key (evita cobrança duplicada)
    idempotency_key = models.CharField(max_length=64, unique=True)

    merchant_id = models.CharField(max_length=64, blank=True)
    wallet_code = models.CharField(max_length=32, blank=True)
    method = models.CharField(max_length=20, choices=PaymentMethod.choices)
    status = models.CharField(max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.PENDING, db_index=True)

    # Calculado no servidor a partir da venda (nunca vem do cliente)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default="MZN")

    reference = models.CharField(max_length=120, blank=True)
    provider_reference = models.CharField(max_length=120, blank=True)
    checkout_url = models.URLField(max_length=500, blank=True)

    customer_name = models.CharField(max_length=120, blank=True)
    customer_email = models.EmailField(blank=True)
    customer_phone = models.CharField(max_length=32, blank=True)
    customer_ip = models.GenericIPAddressField(null=True, blank=True)
    return_url = models.URLField(max_length=500, blank=True)

    raw_response = models.JSONField(default=dict, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.company.name} - venda #{self.sale_id} ({self.status})"


class WebhookEvent(models.Model):
    """Registo de CADA webhook recebido: serve de auditoria e de
    idempotência (`dedupe_key` único impede processar o mesmo evento 2x)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dedupe_key = models.CharField(max_length=64, unique=True)
    event = models.CharField(max_length=60, blank=True)
    payment_id = models.CharField(max_length=64, blank=True, db_index=True)
    merchant_id = models.CharField(max_length=64, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    signature = models.CharField(max_length=200, blank=True)
    signature_valid = models.BooleanField(default=False)
    processed = models.BooleanField(default=False)
    result = models.CharField(max_length=60, blank=True)
    error = models.TextField(blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self):
        return f"{self.event or 'evento'} {self.payment_id} ({'ok' if self.processed else 'pendente'})"
