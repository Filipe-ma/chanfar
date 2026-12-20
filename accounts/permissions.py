"""
Permissões do POS Pro — três camadas, todas verificadas NO BACKEND
(o frontend só esconde menus por conveniência; a segurança real é aqui):

    1. ESTADO DA CONTA  → a empresa está ativa? (pagou / não está suspensa)
    2. PLANO            → o plano da empresa inclui este menu?
    3. CARGO            → o cargo do funcionário permite esta tela?

Perfis:
    • superadmin  (user.is_superuser)  → acesso total.
    • admin da conta (is_company_owner) → tudo o que o PLANO inclui.
    • funcionário                       → só o que o PLANO inclui E o seu
                                          CARGO (Role.allowed_screens) permite.
"""
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from .models import ALL_MENUS, AccountStatus

# ---------------------------------------------------------------------
# CATÁLOGO ÚNICO DE PERMISSÕES  (um só vocabulário: as chaves de MENU)
# ---------------------------------------------------------------------
# Os planos (Plan.menus), os cargos (Role.allowed_screens), a sidebar do
# frontend e o `required_screen` das views usam TODOS a mesma chave de menu.
#
# Para criar uma página/módulo novo:
#   1. acrescente a chave a ALL_MENUS (accounts/models.py);
#   2. coloque-a num grupo de PERMISSION_GROUPS (se um cargo puder recebê-la)
#      ou em OWNER_ONLY_MENUS (se só o dono deve ter);
#   3. use `required_screen = "<chave>"` nas views e acrescente a rota em
#      lib/plans.ts (frontend).
# O teste `test_catalogo_cobre_todos_os_menus` falha se esquecer o passo 2.
PERMISSION_GROUPS = [
    ("main", ["dashboard"]),
    ("sales", ["pos", "online_orders", "retail_display", "transactions", "customers", "returns", "promotions"]),
    ("purchasing", ["marketplace", "purchase_orders", "suppliers"]),
    ("inventory", ["products", "warehouses", "inventory_count"]),
    ("finance", ["accounts_receivable", "accounts_payable", "cash_register", "quotations"]),
    ("management", ["reports"]),
]
GRANTABLE_MENUS = [m for _group, menus in PERMISSION_GROUPS for m in menus]

# Menus que NUNCA se podem dar a um funcionário: só o dono da conta.
OWNER_ONLY_MENUS = {"employees", "roles", "settings", "billing_sms", "earnings"}

# Menus do dono que existem sempre (fora dos planos).
OWNER_SYSTEM_MENUS = ["earnings"]


def _role_menus(user) -> set:
    """Menus que o cargo do utilizador concede (só os atribuíveis)."""
    if not user.role_id:
        return set()
    return {m for m in (user.role.allowed_screens or []) if m in GRANTABLE_MENUS}


def get_allowed_menus(user) -> list:
    """Menus que ESTE utilizador pode ver/usar agora (já considerando
    estado da conta, plano e cargo). É a ÚNICA fonte da verdade: o
    frontend recebe esta lista em /auth/me e não decide nada sozinho."""
    if not (user and user.is_authenticated):
        return []
    if user.is_superuser:
        return list(ALL_MENUS)

    company = user.company
    if company is None or user.status != "active" or not company.has_access:
        return []

    plan_menus = set(company.plan_menus)
    if user.is_company_owner:
        # + menus de SISTEMA do dono (não dependem do plano): "earnings" = ganhos
        # dos pagamentos que os clientes da empresa fazem por Debito Pay.
        return [m for m in ALL_MENUS if m in plan_menus] + list(OWNER_SYSTEM_MENUS)

    role_menus = _role_menus(user)
    return [m for m in ALL_MENUS if m in plan_menus and m in role_menus]


def _deny(message: str, code: str):
    """403 com um `code` legível pela máquina (o frontend usa-o para
    decidir se mostra 'conta suspensa', 'plano não inclui', etc.)."""
    raise PermissionDenied({"detail": message, "code": code})


_STATUS_MESSAGES = {
    AccountStatus.PENDING_APPROVAL: "A sua conta ainda aguarda aprovação.",
    AccountStatus.PENDING_PAYMENT: "Conta aprovada. Escolha um plano e efetue o pagamento para começar.",
    AccountStatus.SUSPENDED: "Conta suspensa por falta de pagamento. Solicite a reativação.",
    AccountStatus.PENDING_REACTIVATION: "Pedido de reativação em análise.",
}


class IsCompanyMember(BasePermission):
    """Usuário precisa ter uma empresa e estar ativo nela. NÃO exige que
    a conta esteja paga — serve para endpoints de assinatura/pagamento."""

    message = "Você precisa pertencer a uma empresa ativa para acessar este recurso."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.company_id and user.status == "active")


class IsCompanyOwner(IsCompanyMember):
    """Só o dono da empresa (admin da conta). Usado nos pagamentos de
    plano, que funcionam mesmo com a conta ainda não ativa."""

    message = "Apenas o proprietário da conta pode fazer isto."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.is_company_owner


class IsSuperAdmin(BasePermission):
    """Apenas superadmin da plataforma (aprova contas, reativa...)."""

    message = "Apenas o superadmin pode fazer isto."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_superuser)


class HasScreenPermission(BasePermission):
    """Verifica, nesta ordem: conta ativa → plano inclui o menu → cargo
    permite a tela. A tela exigida vem de `required_screen` na view."""

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.company_id and user.status == "active"):
            return False

        # Superadmin passa sempre (inclui superuser que também tenha empresa).
        if user.is_superuser:
            return True

        company = user.company

        # 1) ESTADO DA CONTA — sem pagamento/aprovação nada funciona.
        if not company.has_access:
            _deny(
                _STATUS_MESSAGES.get(company.account_status, "A conta não está ativa."),
                f"account_{company.account_status}",
            )

        required = getattr(view, "required_screen", None)
        if required is None:
            return True

        # `required_screen` pode ser UMA chave ou várias (basta ter UMA delas).
        # Ex.: listar produtos serve ao POS e à gestão de produtos.
        screens = [required] if isinstance(required, str) else list(required)

        # 2) PLANO — pelo menos um dos menus tem de estar no plano.
        in_plan = [m for m in screens if company.plan_allows(m)]
        if not in_plan:
            _deny("O plano da sua conta não inclui esta funcionalidade.", "plan_menu_not_included")

        # 3) CARGO — o dono tem tudo o que o plano inclui; funcionário só
        #    o que o cargo permite (e nunca os menus só-do-dono).
        if user.is_company_owner:
            return True
        return bool(set(in_plan) & _role_menus(user))
