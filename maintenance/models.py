from django.conf import settings
from django.db import models


class MaintenanceRecord(models.Model):
    SEVERITY_CHOICES = [("normal", "Normal"), ("serious", "Grave")]

    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="maintenance_records")
    item = models.CharField("Mesa / equipamento", max_length=150)
    customer_name = models.CharField("Cliente", max_length=120, blank=True)
    customer_phone = models.CharField("Telefone", max_length=32, blank=True)
    problem = models.TextField("Problema")
    solution = models.TextField("Solução", blank=True)
    severity = models.CharField(max_length=8, choices=SEVERITY_CHOICES, default="normal")
    resolved = models.BooleanField("Resolvido", default=False)
    refund_required = models.BooleanField("Exige reembolso", default=False)
    refund_amount = models.DecimalField("Valor a reembolsar", max_digits=12, decimal_places=2, default=0)
    refunded_at = models.DateTimeField("Reembolsado em", null=True, blank=True)
    refunded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"#{self.pk} {self.item}"
