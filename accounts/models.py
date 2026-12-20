import random
import secrets
import string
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


# =====================================================================
# CICLO DE VIDA DA CONTA (empresa) + PLANOS
# =====================================================================
# Neste projeto personalizado:
#   • Toda a empresa começa ATIVA (sem aprovação, sem pagamento).
#   • O plano default é "starter".
#   • "Pago para sempre": a conta não expira, não há lembretes nem suspensão.
#   • Os estados de pagamento continuam a existir (para compatibilidade com
#     o resto do código e para uso futuro), mas nunca são aplicados por
#     defeito.
class AccountStatus(models.TextChoices):
    PENDING_APPROVAL = "pending_approval", _("Aguardando aprovação")
    PENDING_PAYMENT = "pending_payment", _("Aguardando pagamento")
    ACTIVE = "active", _("Ativa")
    PAYMENT_REMINDER = "payment_reminder", _("Lembrete de pagamento")
    SUSPENDED = "suspended", _("Suspensa")
    PENDING_REACTIVATION = "pending_reactivation", _("Aguardando reativação")


# Estados em que a empresa PODE usar o sistema.
ACCESS_STATUSES = (AccountStatus.ACTIVE, AccountStatus.PAYMENT_REMINDER)

# Estados em que a empresa pode iniciar um pagamento de plano.
PAYABLE_STATUSES = (
    AccountStatus.PENDING_PAYMENT,
    AccountStatus.ACTIVE,
    AccountStatus.PAYMENT_REMINDER,
    AccountStatus.SUSPENDED,
    AccountStatus.PENDING_REACTIVATION,
)

# Todos os "menus" (módulos/telas) que um plano pode incluir.
ALL_MENUS = [
    "dashboard", "pos", "online_orders", "retail_display",
    "marketplace", "purchase_orders", "suppliers",
    "transactions", "customers", "returns", "promotions",
    "products", "warehouses", "inventory_count",
    "accounts_receivable", "accounts_payable", "cash_register",
    "quotations", "billing_sms",
    "employees", "roles", "reports", "settings",
]


# Períodos que o cliente pode pagar de uma vez (em meses).
PAYMENT_TERMS = (1, 2, 3, 4, 5, 12, 48)


def term_days(plan, months: int) -> int:
    """Quantos DIAS de acesso um pagamento de `months` meses compra."""
    if plan.duration_days == 30:
        return {12: 365, 48: 1461}.get(months, months * 30)
    return months * plan.duration_days


class Plan(models.Model):
    """Plano comercial. O PREÇO OFICIAL vive aqui."""

    slug = models.SlugField(_("Identificador"), max_length=40, unique=True)
    name = models.CharField(_("Nome"), max_length=80)
    description = models.TextField(_("Descrição"), blank=True)
    badge = models.CharField(max_length=24, blank=True)
    color = models.CharField(max_length=80, blank=True, help_text="Gradiente tailwind usado nos cartões")
    price = models.DecimalField(_("Preço"), max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(_("Moeda"), max_length=3, default="MZN")
    duration_days = models.PositiveIntegerField(_("Duração (dias)"), default=30)
    menus = models.JSONField(_("Menus incluídos"), default=list, blank=True)
    transaction_fee_percent = models.DecimalField(
        _("Comissão sobre vendas (%)"), max_digits=5, decimal_places=2, default=0,
        help_text="Percentagem retida pela plataforma nas vendas pagas por Debito Pay",
    )
    max_employees = models.PositiveIntegerField(null=True, blank=True, help_text="Vazio = ilimitado")
    max_products = models.PositiveIntegerField(null=True, blank=True, help_text="Vazio = ilimitado")
    is_active = models.BooleanField(_("Ativo"), default=True)
    order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "price"]

    def __str__(self):
        return f"{self.name} ({self.price} {self.currency})"

    METHOD_CURRENCY = {"mpesa": "MZN", "emola": "MZN", "mkesh": "MZN", "visa_mastercard": "MZN", "payfast": "ZAR"}

    def price_for(self, method: str):
        override = next((m for m in self.method_prices.all() if m.method == method), None)
        if override:
            return override.price, override.currency
        if self.METHOD_CURRENCY.get(method) == self.currency:
            return self.price, self.currency
        return None

    def available_methods(self) -> list:
        result = []
        for method in self.METHOD_CURRENCY:
            found = self.price_for(method)
            if found:
                result.append({"method": method, "price": found[0], "currency": found[1]})
        return result

    def clean(self):
        invalid = [m for m in (self.menus or []) if m not in ALL_MENUS]
        if invalid:
            raise ValidationError({"menus": f"Menus desconhecidos: {', '.join(invalid)}"})


class PlanMethodPrice(models.Model):
    """Preço de um plano para UM método de pagamento (opcional)."""

    METHOD_CHOICES = [(k, k) for k in ("mpesa", "emola", "mkesh", "visa_mastercard", "payfast")]

    plan = models.ForeignKey(Plan, on_delete=models.CASCADE, related_name="method_prices")
    method = models.CharField(max_length=20, choices=METHOD_CHOICES)
    price = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, default="MZN")

    class Meta:
        unique_together = [("plan", "method")]
        ordering = ["method"]

    def __str__(self):
        return f"{self.plan.name} / {self.method}: {self.price} {self.currency}"

    def clean(self):
        expected = Plan.METHOD_CURRENCY.get(self.method)
        if expected and self.currency != expected:
            raise ValidationError({"currency": f"{self.method} só aceita {expected}."})


class Company(models.Model):
    PLAN_CHOICES = [
        ("starter", "Starter"),
        ("business", "Business"),
        ("pro", "Pro"),
    ]

    name = models.CharField(_("Nome da Empresa"), max_length=150)
    slug = models.SlugField(max_length=160, unique=True, blank=True)
    tax_id = models.CharField(_("NUIT"), max_length=32, blank=True)
    address = models.CharField(_("Endereço"), max_length=255, blank=True)
    phone = models.CharField(_("Telefone"), max_length=32, blank=True)
    email = models.EmailField(_("E-mail"), blank=True)
    plan = models.CharField(max_length=16, choices=PLAN_CHOICES, default="starter")
    invite_code = models.CharField(max_length=8, unique=True, default=generate_invite_code, editable=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    subscription_plan = models.ForeignKey(
        Plan, on_delete=models.SET_NULL, null=True, blank=True, related_name="companies"
    )
    # ── DEFAULT: conta ATIVA desde o início (sem aprovação, sem pagamento).
    account_status = models.CharField(
        max_length=24, choices=AccountStatus.choices, default=AccountStatus.ACTIVE, db_index=True
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True, help_text="Início do ciclo de cobrança atual")
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    suspended_at = models.DateTimeField(null=True, blank=True)
    paid_days = models.PositiveIntegerField(null=True, blank=True)

    # ── "Pago para sempre": quando True, a conta nunca expira nem é suspensa.
    #    O ciclo de vida automático (tarefa periódica) ignora esta empresa.
    paid_forever = models.BooleanField(
        _("Pago para sempre"), default=True, db_index=True,
        help_text="Se ativo, a conta nunca expira nem é suspensa."
    )

    class Meta:
        verbose_name_plural = "Companies"

    def __str__(self):
        return self.name

    @property
    def has_access(self) -> bool:
        """True se a empresa pode usar o sistema agora."""
        if self.paid_forever:
            return self.is_active
        return self.is_active and self.account_status in ACCESS_STATUSES

    @property
    def plan_menus(self) -> list:
        return list(self.subscription_plan.menus) if self.subscription_plan_id else []

    def plan_allows(self, menu: str) -> bool:
        return menu in self.plan_menus

    @property
    def cycle_days(self) -> int:
        if self.paid_forever:
            return 36500  # ~100 anos
        if self.paid_days:
            return self.paid_days
        return self.subscription_plan.duration_days if self.subscription_plan_id else 30

    @property
    def next_due_at(self):
        if self.paid_forever:
            return None  # nunca vence
        if not self.activated_at:
            return None
        return self.activated_at + timedelta(days=self.cycle_days)

    def approve(self):
        """Mantido por compatibilidade. Neste projeto a conta já nasce ativa."""
        if self.account_status != AccountStatus.PENDING_APPROVAL:
            return False
        self.account_status = AccountStatus.ACTIVE
        self.approved_at = timezone.now()
        self.activated_at = timezone.now()
        self.save(update_fields=["account_status", "approved_at", "activated_at"])
        return True

    def activate(self, plan=None, days=None):
        """Ativa (ou renova) a conta. Neste projeto, o default é já estar ativa."""
        now = timezone.now()
        update = ["account_status", "activated_at", "reminder_sent_at", "suspended_at", "paid_days"]
        target = plan or self.subscription_plan
        days = days or (target.duration_days if target else 30)

        extend = (
            not self.paid_forever
            and self.account_status == AccountStatus.ACTIVE
            and self.activated_at is not None
            and self.next_due_at is not None and self.next_due_at > now
            and (plan is None or plan.pk == self.subscription_plan_id)
        )
        if extend:
            self.paid_days = self.cycle_days + days
        else:
            self.activated_at = now
            self.paid_days = days

        if plan is not None:
            self.subscription_plan = plan
            update.append("subscription_plan")
            if plan.slug in dict(self.PLAN_CHOICES):
                self.plan = plan.slug
                update.append("plan")
        self.account_status = AccountStatus.ACTIVE
        self.reminder_sent_at = None
        self.suspended_at = None
        self.save(update_fields=update)

    def request_reactivation(self):
        if self.account_status != AccountStatus.SUSPENDED:
            return False
        self.account_status = AccountStatus.PENDING_REACTIVATION
        self.save(update_fields=["account_status"])
        return True

    @property
    def owner_phone(self) -> str:
        if self.phone:
            return self.phone
        owner = self.employees.filter(is_company_owner=True).exclude(phone="").first()
        return owner.phone if owner else ""

    def save(self, *args, **kwargs):
        # Default: conta ativa, paga para sempre, ativada agora.
        if self._state.adding:
            if self.account_status == AccountStatus.PENDING_APPROVAL:
                self.account_status = AccountStatus.ACTIVE
            if self.paid_forever:
                self.account_status = AccountStatus.ACTIVE
                if not self.activated_at:
                    self.activated_at = timezone.now()
        if not self.slug:
            base_slug = slugify(self.name) or "empresa"
            slug = base_slug
            i = 1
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
    return secrets.token_urlsafe(32)


class Invitation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pendente"
        ACCEPTED = "accepted", "Aceite"
        CANCELLED = "cancelled", "Cancelado"
        EXPIRED = "expired", "Expirado"

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="invitations")
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="sent_invitations")
    role = models.ForeignKey("Role", on_delete=models.SET_NULL, null=True, blank=True, related_name="invitations")
    invitee_name = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    token = models.CharField(max_length=64, unique=True, default=_invitation_token, editable=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    expires_at = models.DateTimeField()
    accepted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Convite {self.company.name} → {self.email or self.phone} ({self.effective_status})"

    @property
    def effective_status(self) -> str:
        if self.status == self.Status.PENDING and self.expires_at <= timezone.now():
            return self.Status.EXPIRED
        return self.status