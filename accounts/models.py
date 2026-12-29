import random
import string
import secrets
from calendar import monthrange
from datetime import timedelta

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.conf import settings
from django.db import models
from django.template.defaultfilters import slugify
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


def generate_invite_code():
    return "".join(random.choices(string.ascii_uppercase + string.digits, k=8))


# Módulos do sistema (chaves usadas pelos cargos, pela sidebar e pelas views).
ALL_MENUS = [
    "dashboard", "pos", "online_orders", "retail_display",
    "marketplace", "purchase_orders", "suppliers",
    "transactions", "customers", "returns", "promotions", "maintenance",
    "products", "warehouses", "inventory_count",
    "accounts_receivable", "accounts_payable", "cash_register",
    "quotations", "employees", "roles", "reports", "settings",
]


class Company(models.Model):
    """Empresa do cliente. O acesso depende apenas da licença: paga uma única vez,
    por mês ou por ano. Só é bloqueada por falta de pagamento (ou manualmente)."""

    class Billing(models.TextChoices):
        LIFETIME = "lifetime", _("Pagamento único")
        MONTHLY = "monthly", _("Mensal")
        ANNUAL = "annual", _("Anual")

    name = models.CharField(_("Nome da Empresa"), max_length=150)
    slug = models.SlugField(max_length=160, unique=True, blank=True)
    tax_id = models.CharField(_("NUIT"), max_length=32, blank=True)
    address = models.CharField(_("Endereço"), max_length=255, blank=True)
    phone = models.CharField(_("Telefone"), max_length=32, blank=True)
    email = models.EmailField(_("E-mail"), blank=True)
    invite_code = models.CharField(max_length=8, unique=True, default=generate_invite_code, editable=False)
    is_active = models.BooleanField(_("Ativa"), default=True, help_text="Desligar bloqueia o acesso.")
    created_at = models.DateTimeField(auto_now_add=True)

    billing_cycle = models.CharField(_("Forma de pagamento"), max_length=8, choices=Billing.choices,
                                     default=Billing.LIFETIME)
    paid_until = models.DateField(_("Pago até"), null=True, blank=True,
                                  help_text="Obrigatório para pagamento mensal ou anual.")

    class Meta:
        verbose_name_plural = "Companies"

    def __str__(self):
        return self.name

    def clean(self):
        if self.billing_cycle != self.Billing.LIFETIME and not self.paid_until:
            raise ValidationError({"paid_until": "Indique até quando está pago."})

    @property
    def has_access(self) -> bool:
        if not self.is_active:
            return False
        if self.billing_cycle == self.Billing.LIFETIME:
            return True
        if not self.paid_until:
            return False
        grace = timedelta(days=settings.LICENSE_GRACE_DAYS)
        return timezone.localdate() <= self.paid_until + grace

    def register_payment(self):
        """Acrescenta um período (mês ou ano) a partir do fim do período pago ou de hoje."""
        if self.billing_cycle == self.Billing.LIFETIME:
            return
        start = max(self.paid_until or timezone.localdate(), timezone.localdate())
        months = 1 if self.billing_cycle == self.Billing.MONTHLY else 12
        total = start.month - 1 + months
        year, month = start.year + total // 12, total % 12 + 1
        self.paid_until = start.replace(year=year, month=month,
                                        day=min(start.day, monthrange(year, month)[1]))
        self.save(update_fields=["paid_until"])

    def save(self, *args, **kwargs):
        if not self.slug:
            base_slug = slugify(self.name) or "empresa"
            slug, i = base_slug, 1
            while Company.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                i += 1
                slug = f"{base_slug}-{i}"
            self.slug = slug
        super().save(*args, **kwargs)


class Role(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="roles")
    name = models.CharField(max_length=64)
    allowed_screens = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("company", "name")
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.company.name})"


class User(AbstractUser):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("pending", "Pending"),
        ("rejected", "Rejected"),
    ]

    company = models.ForeignKey(Company, on_delete=models.CASCADE, null=True, blank=True, related_name="employees")
    role = models.ForeignKey(Role, on_delete=models.SET_NULL, null=True, blank=True, related_name="users")
    is_company_owner = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="active")
    phone = models.CharField(max_length=32, blank=True, help_text="Formato E.164, ex: +258841234567")

    class Meta:
        ordering = ["username"]

    def __str__(self):
        return self.get_full_name() or self.username


# =====================================================================
# VÁRIAS EMPRESAS POR UTILIZADOR + CONVITES
# =====================================================================
class Membership(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Ativo"
        PENDING = "pending", "Pendente"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="memberships")
    role = models.ForeignKey("Role", on_delete=models.SET_NULL, null=True, blank=True, related_name="memberships")
    is_owner = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "company")]
        ordering = ["joined_at"]

    def __str__(self):
        return f"{self.user} @ {self.company} ({self.status})"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        type(self.user).objects.filter(pk=self.user_id, company_id=self.company_id).update(
            role=self.role_id, is_company_owner=self.is_owner, status=self.status
        )


def _invitation_token():
    """Só existe porque a migração 0002 a referencia."""
    return secrets.token_urlsafe(32)
