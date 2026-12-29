"""
Permissões, sempre verificadas no backend (o frontend só esconde menus):
    1. LICENÇA → a empresa está com o pagamento em dia?
    2. CARGO   → o cargo do funcionário permite este módulo?
O superadmin tem tudo; o dono tem todos os módulos.
"""
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from .models import ALL_MENUS

# Módulos que um cargo pode receber, agrupados. Módulo novo: acrescentar a ALL_MENUS
# e aqui (ou em OWNER_ONLY_MENUS) e usar `required_screen` na view.
PERMISSION_GROUPS = [
    ("main", ["dashboard"]),
    ("sales", ["pos", "online_orders", "retail_display", "transactions", "customers", "returns", "promotions", "maintenance"]),
    ("purchasing", ["marketplace", "purchase_orders", "suppliers"]),
    ("inventory", ["products", "warehouses", "inventory_count"]),
    ("finance", ["accounts_receivable", "accounts_payable", "cash_register", "quotations"]),
    ("management", ["reports"]),
]
GRANTABLE_MENUS = [m for _group, menus in PERMISSION_GROUPS for m in menus]

# Menus que NUNCA se podem dar a um funcionário: só o dono da conta.
OWNER_ONLY_MENUS = {"employees", "roles", "settings"}


def _role_menus(user) -> set:
    """Menus que o cargo do utilizador concede (só os atribuíveis)."""
    if not user.role_id:
        return set()
    return {m for m in (user.role.allowed_screens or []) if m in GRANTABLE_MENUS}


def get_allowed_menus(user) -> list:
    """Módulos que ESTE utilizador pode usar agora. O frontend recebe-os em /auth/me."""
    if not (user and user.is_authenticated):
        return []
    if user.is_superuser:
        return list(ALL_MENUS)
    company = user.company
    if company is None or user.status != "active" or not company.has_access:
        return []
    if user.is_company_owner:
        return list(ALL_MENUS)
    role_menus = _role_menus(user)
    return [m for m in ALL_MENUS if m in role_menus]


def _deny(message: str, code: str):
    """403 com um `code` legível pela máquina."""
    raise PermissionDenied({"detail": message, "code": code})


class IsCompanyMember(BasePermission):
    """Usuário precisa ter uma empresa e estar ativo nela. NÃO exige que
    a conta esteja paga — serve para endpoints de assinatura/pagamento."""

    message = "Você precisa pertencer a uma empresa ativa para acessar este recurso."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.company_id and user.status == "active")


class IsCompanyOwner(IsCompanyMember):
    message = "Apenas o proprietário da conta pode fazer isto."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.is_company_owner


class HasScreenPermission(BasePermission):
    """Licença em dia e, depois, cargo com o módulo exigido em `required_screen`
    (uma chave ou várias: basta uma)."""

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.company_id and user.status == "active"):
            return False
        if user.is_superuser:
            return True
        if not user.company.has_access:
            _deny("Acesso bloqueado por falta de pagamento. Contacte o fornecedor do sistema.",
                  "license_expired")
        required = getattr(view, "required_screen", None)
        if required is None or user.is_company_owner:
            return True
        screens = {required} if isinstance(required, str) else set(required)
        return bool(screens & _role_menus(user))
