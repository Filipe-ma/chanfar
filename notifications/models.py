from django.conf import settings
from django.db import models


class SmsMessage(models.Model):
    """Registro de cada SMS que o sistema tentou enviar - serve tanto de
    auditoria quanto de log para depurar o gateway (que ainda será
    conectado)."""

    STATUS_CHOICES = [
        ("queued", "Na fila"),
        ("sent", "Enviado"),
        ("failed", "Falhou"),
        ("skipped_no_credit", "Sem crédito"),
    ]
    EVENT_CHOICES = [
        ("account_created", "Conta criada"),
        ("company_created", "Empresa criada"),
        ("sale_completed", "Venda concluída"),
        ("employee_approved", "Funcionário aprovado"),
        ("sms_credit_purchased", "Créditos de SMS comprados"),
        ("other", "Outro"),
    ]

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, null=True, blank=True, related_name="sms_messages")
    to_phone = models.CharField(max_length=32)
    body = models.TextField()
    event = models.CharField(max_length=32, choices=EVENT_CHOICES, default="other")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="queued")
    provider = models.CharField(max_length=32, blank=True)
    provider_response = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"SMS -> {self.to_phone} [{self.status}]"
