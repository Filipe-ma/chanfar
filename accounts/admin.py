from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Company, Role, User


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    """Licença do cliente. Só o fornecedor do sistema (superadmin) usa este ecrã."""

    list_display = ("name", "billing_cycle", "paid_until", "access", "is_active")
    list_filter = ("billing_cycle", "is_active")
    search_fields = ("name", "slug")
    readonly_fields = ("invite_code",)
    actions = ["register_payment"]

    @admin.display(boolean=True, description="Com acesso")
    def access(self, obj):
        return obj.has_access

    @admin.action(description="Registar pagamento (+1 mês ou +1 ano)")
    def register_payment(self, request, queryset):
        for company in queryset:
            company.register_payment()
        self.message_user(request, "Pagamento registado.", messages.SUCCESS)


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ("name", "company")
    list_filter = ("company",)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "company", "role", "is_company_owner", "status", "is_staff")
    list_filter = ("company", "status", "is_company_owner", "is_staff")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Empresa", {"fields": ("company", "role", "is_company_owner", "status", "phone")}),
    )
