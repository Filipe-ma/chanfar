from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import ALL_MENUS, AccountStatus, Company, Plan, PlanMethodPrice, Role, User


class PlanAdminForm(forms.ModelForm):
    """Deixa o superadmin ESCOLHER os menus do plano com caixas de seleção
    (em vez de editar JSON à mão)."""

    menus = forms.MultipleChoiceField(
        choices=[(m, m) for m in ALL_MENUS],
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="Menus incluídos",
    )

    class Meta:
        model = Plan
        fields = "__all__"


class PlanMethodPriceInline(admin.TabularInline):
    """Preço do plano por método (M-Pesa, e-Mola, ...). Vazio = usa o preço base."""

    model = PlanMethodPrice
    extra = 0


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    form = PlanAdminForm
    inlines = [PlanMethodPriceInline]
    list_display = ("name", "slug", "price", "currency", "transaction_fee_percent", "duration_days", "is_active", "order")
    list_editable = ("is_active", "order")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "account_status", "subscription_plan", "activated_at", "is_active", "created_at")
    list_filter = ("account_status", "subscription_plan", "is_active")
    search_fields = ("name", "slug", "invite_code")
    # Datas do ciclo são geridas pelo sistema (webhook/tarefa diária).
    readonly_fields = ("approved_at", "activated_at", "reminder_sent_at", "suspended_at", "invite_code")
    actions = ["approve_selected", "reactivate_selected"]

    @admin.action(description="Aprovar contas selecionadas (pending_approval → pending_payment)")
    def approve_selected(self, request, queryset):
        done = sum(1 for c in queryset.filter(account_status=AccountStatus.PENDING_APPROVAL) if c.approve())
        self.message_user(request, f"{done} conta(s) aprovada(s).", messages.SUCCESS)

    @admin.action(description="Reativar manualmente (suspensa/pendente de reativação → ativa)")
    def reactivate_selected(self, request, queryset):
        done = 0
        for c in queryset.filter(account_status__in=[AccountStatus.SUSPENDED, AccountStatus.PENDING_REACTIVATION]):
            if c.subscription_plan_id:
                c.activate()
                done += 1
        self.message_user(request, f"{done} conta(s) reativada(s).", messages.SUCCESS)


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ("name", "company")
    list_filter = ("company",)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "company", "role", "is_company_owner", "status", "is_staff")
    list_filter = ("company", "status", "is_company_owner", "is_staff")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("SaaS", {"fields": ("company", "role", "is_company_owner", "status", "phone")}),
    )
