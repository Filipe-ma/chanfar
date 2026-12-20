import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models


class SmsWallet(models.Model):
    """Saldo de créditos de SMS de uma empresa. 1 crédito = 1 SMS."""

    company = models.OneToOneField("accounts.Company", on_delete=models.CASCADE, related_name="sms_wallet")
    balance = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.company.name}: {self.balance} créditos"

    def has_credit(self):
        return self.balance > 0

    def debit_one(self) -> bool:
        """Debita 1 crédito atomicamente. Retorna False se não havia saldo."""
        from django.db import transaction
        with transaction.atomic():
            wallet = SmsWallet.objects.select_for_update().get(pk=self.pk)
            if wallet.balance < 1:
                return False
            wallet.balance -= 1
            wallet.save(update_fields=["balance"])
            self.balance = wallet.balance
        return True

    def credit(self, amount: int):
        from django.db import transaction
        with transaction.atomic():
            wallet = SmsWallet.objects.select_for_update().get(pk=self.pk)
            wallet.balance += amount
            wallet.save(update_fields=["balance"])
            self.balance = wallet.balance


class SmsPurchase(models.Model):
    """Pedido de compra de créditos de SMS via mobile money.

    Fluxo (sem API direta do M-Pesa/e-Mola/mKesh ainda): a empresa paga
    para o número de agente informado e envia o ID/referência da
    transação; um operador (ou webhook, quando existir) confirma e os
    créditos são debitados na hora."""

    PROVIDER_CHOICES = [
        ("mpesa", "M-Pesa"),
        ("emola", "e-Mola"),
        ("mkesh", "mKesh"),
    ]
    STATUS_CHOICES = [
        ("pending", "Pendente"),
        ("confirmed", "Confirmado"),
        ("rejected", "Rejeitado"),
    ]

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="sms_purchases")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    quantity = models.PositiveIntegerField(help_text="Quantidade de créditos SMS solicitados")
    unit_price = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("1.5"))
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    provider = models.CharField(max_length=16, choices=PROVIDER_CHOICES)
    payer_phone = models.CharField(max_length=32, help_text="Número que fez o pagamento")
    reference_code = models.CharField(max_length=64, help_text="ID/referência da transação de mobile money")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.company.name} - {self.quantity} créditos ({self.status})"

    def save(self, *args, **kwargs):
        if not self.total_amount:
            self.total_amount = self.unit_price * self.quantity
        super().save(*args, **kwargs)

    def confirm(self, reviewed_by=None):
        from django.db import transaction
        from django.utils import timezone
        if self.status != "pending":
            return
        with transaction.atomic():
            self.status = "confirmed"
            self.reviewed_by = reviewed_by
            self.reviewed_at = timezone.now()
            self.save(update_fields=["status", "reviewed_by", "reviewed_at"])
            wallet, _ = SmsWallet.objects.get_or_create(company=self.company)
            wallet.credit(self.quantity)

    def reject(self, reviewed_by=None):
        from django.utils import timezone
        if self.status != "pending":
            return
        self.status = "rejected"
        self.reviewed_by = reviewed_by
        self.reviewed_at = timezone.now()
        self.save(update_fields=["status", "reviewed_by", "reviewed_at"])



# =====================================================================
# PAGAMENTO DO PLANO (Debito Pay)
# ---------------------------------------------------------------------
# Diferente de SmsPurchase (créditos de SMS, confirmados à mão), estes
# pagamentos são de ASSINATURA do plano e são confirmados automaticamente
# pelo webhook do Debito Pay.
# =====================================================================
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


class PaymentKind(models.TextChoices):
    """O que o pagamento paga. Em ambos os casos o dinheiro entra na MESMA
    conta Debito Pay; o razão (LedgerEntry) diz de quem é cada parte."""

    PLAN = "plan_subscription", "Assinatura de plano"   # 100% da plataforma
    SALE = "sale", "Venda de um cliente da empresa"      # da empresa, menos comissão


class Payment(models.Model):
    """Uma tentativa de pagamento de plano. É criado ANTES de falar com o
    Debito Pay (assim o webhook nunca chega a um pagamento inexistente)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="payments")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    kind = models.CharField(max_length=20, choices=PaymentKind.choices, default=PaymentKind.PLAN, db_index=True)
    # Só para kind=plan_subscription
    plan = models.ForeignKey("accounts.Plan", on_delete=models.PROTECT, null=True, blank=True, related_name="payments")
    # Só para kind=sale
    sale = models.ForeignKey("sales.Sale", on_delete=models.SET_NULL, null=True, blank=True, related_name="payments")

    # ID do pagamento no Debito Pay (preenchido quando a API responde)
    payment_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    # Chave enviada no header X-Idempotency-Key (evita cobrança duplicada)
    idempotency_key = models.CharField(max_length=64, unique=True)

    merchant_id = models.CharField(max_length=64, blank=True)
    wallet_code = models.CharField(max_length=32, blank=True)
    method = models.CharField(max_length=20, choices=PaymentMethod.choices)
    status = models.CharField(max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.PENDING, db_index=True)

    # Valor e moeda COPIADOS do Plan no momento da criação (nunca do cliente)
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

    # Só para planos: quantos meses foram pagos de uma vez (1-5, 12 = 1 ano, 48 = 4 anos)
    # e quantos DIAS de acesso isso compra (calculado no servidor na criação).
    months = models.PositiveSmallIntegerField(default=1)
    period_days = models.PositiveIntegerField(default=0)

    # Divisão do valor (preenchida na confirmação de vendas):
    #   platform_fee = comissão da plataforma; company_net = o que fica para a empresa.
    platform_fee = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    company_net = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    raw_response = models.JSONField(default=dict, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        what = self.plan.name if self.plan_id else f"venda #{self.sale_id}"
        return f"{self.company.name} - {what} ({self.status})"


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



# =====================================================================
# RAZÃO (LEDGER) — quem ganha quanto
# ---------------------------------------------------------------------
# Todo o dinheiro entra na MESMA conta Debito Pay. Este razão regista, para
# cada confirmação, de QUEM é cada parte:
#   company = NULL  → plataforma (planos + comissões)
#   company = X     → empresa X (vendas dos seus clientes, menos comissão)
# Valores com sinal: crédito (+) aumenta o saldo; débito (−) diminui.
#   saldo da empresa    = soma dos lançamentos dela (o que a plataforma lhe deve)
#   receita plataforma  = soma dos lançamentos com company NULL
# Invariante: plataforma + Σ saldos das empresas = dinheiro recebido − pago (payouts).
# =====================================================================
class LedgerKind(models.TextChoices):
    PLAN_REVENUE = "plan_revenue", "Receita de plano (plataforma)"
    SALE_NET = "sale_net", "Venda — parte da empresa"
    SALE_FEE = "sale_fee", "Venda — comissão da plataforma"
    REFUND = "refund", "Reembolso (estorno)"
    PAYOUT = "payout", "Pagamento à empresa (payout)"
    PAYOUT_REVERSAL = "payout_reversal", "Payout revertido"
    ADJUSTMENT = "adjustment", "Ajuste manual"


class LedgerEntry(models.Model):
    # `ref` único = idempotência: o mesmo evento nunca lança duas vezes
    # (ex.: "pay:<uuid>:sale_net"). Webhook repetido não duplica saldo.
    ref = models.CharField(max_length=120, unique=True)
    company = models.ForeignKey("accounts.Company", on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_entries")
    kind = models.CharField(max_length=20, choices=LedgerKind.choices, db_index=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)  # com sinal
    currency = models.CharField(max_length=3, default="MZN")
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_entries")
    payout = models.ForeignKey("billing.Payout", on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_entries")
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["company", "currency"], name="billing_led_company_5b1f6e_idx")]

    def __str__(self):
        owner = self.company.name if self.company_id else "PLATAFORMA"
        return f"{owner}: {self.amount} {self.currency} ({self.kind})"


class Payout(models.Model):
    """Dinheiro que a PLATAFORMA paga a uma empresa (B2C M-Pesa), abatendo o
    saldo que lhe é devido. Só o superadmin cria."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pendente"
        SUCCESS = "success", "Enviado"
        FAILED = "failed", "Falhou"

    company = models.ForeignKey("accounts.Company", on_delete=models.PROTECT, related_name="payouts")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default="MZN")
    phone = models.CharField(max_length=32)
    reference = models.CharField(max_length=60, unique=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    provider_reference = models.CharField(max_length=120, blank=True)
    raw_response = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Payout {self.reference}: {self.amount} {self.currency} → {self.company.name} ({self.status})"
