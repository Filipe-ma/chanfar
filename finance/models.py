from django.conf import settings
from django.db import models
from django.db.models import Q

User = settings.AUTH_USER_MODEL


def money(label):
    return models.DecimalField(label, max_digits=12, decimal_places=2, default=0)


class CompanyModel(models.Model):
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="+")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True
        ordering = ["-created_at"]


class CashSession(CompanyModel):
    opening_balance = money("Saldo inicial")
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    expected_balance = money("Saldo esperado")
    counted_balance = money("Saldo contado")

    class Meta(CompanyModel.Meta):
        constraints = [models.UniqueConstraint(
            fields=["company"], condition=Q(closed_at__isnull=True), name="um_caixa_aberto_por_empresa")]


class CashMovement(models.Model):
    session = models.ForeignKey(CashSession, on_delete=models.CASCADE, related_name="movements")
    kind = models.CharField(max_length=3, choices=[("in", "Entrada"), ("out", "Saída")])
    description = models.CharField(max_length=200)
    amount = money("Valor")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class Payable(CompanyModel):
    supplier = models.ForeignKey("suppliers.Supplier", on_delete=models.PROTECT, related_name="payables")
    description = models.CharField("Descrição", max_length=200)
    amount = money("Valor")
    paid_amount = money("Valor pago")
    due_date = models.DateField("Vencimento")


class SaleReturn(CompanyModel):
    STATUS_CHOICES = [("pending", "Pendente"), ("refunded", "Reembolsada"), ("rejected", "Rejeitada")]

    sale = models.ForeignKey("sales.Sale", on_delete=models.PROTECT, related_name="returns")
    reason = models.CharField("Motivo", max_length=255)
    refund_method = models.CharField(max_length=16, choices=[
        ("cash", "Dinheiro"), ("card", "Cartão"), ("mobile_money", "Mobile Money")], default="cash")
    restock = models.BooleanField("Repor no stock", default=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="pending")
    total = money("Total")
    resolved_at = models.DateTimeField(null=True, blank=True)


class SaleReturnItem(models.Model):
    sale_return = models.ForeignKey(SaleReturn, on_delete=models.CASCADE, related_name="items")
    sale_item = models.ForeignKey("sales.SaleItem", on_delete=models.PROTECT, related_name="+")
    qty = models.PositiveIntegerField()


class InventoryCount(CompanyModel):
    notes = models.CharField("Observações", max_length=255, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)


class InventoryCountItem(models.Model):
    count = models.ForeignKey(InventoryCount, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("inventory.Product", on_delete=models.CASCADE, related_name="+")
    expected = models.IntegerField()
    counted = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["product__name"]


class Customer(models.Model):
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="+")
    name = models.CharField("Nome", max_length=120)
    phone = models.CharField("Telefone", max_length=32, blank=True)
    email = models.EmailField("E-mail", blank=True)
    address = models.CharField("Endereço", max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class CustomerPayment(models.Model):
    """Parcela que um cliente tem de pagar."""

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="+")
    cliente = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="payments")
    valor_total = money("Valor")
    data_vencimento = models.DateField("Vencimento")
    data_pagamento = models.DateField("Pago em", null=True, blank=True)
    parcela_numero = models.PositiveIntegerField(default=1)
    total_parcelas = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["data_vencimento", "id"]
