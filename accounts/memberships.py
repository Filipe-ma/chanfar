"""
Regras de pertença a empresas (Membership) e troca de empresa ativa.

Ideia central: `user.company / role / is_company_owner / status` guardam a
empresa ATIVA (o contexto de trabalho). Cada empresa a que o utilizador pertence
tem uma Membership. Trocar de empresa = copiar a Membership escolhida para o utilizador.
"""
from django.db import transaction

from .models import Company, Membership


def mirror_user_to_membership(user):
    """Chamado quando o User é gravado: o contexto do utilizador reflete-se na
    Membership da empresa ativa (cria-a se for código antigo que só mexeu no User)."""
    if not user.company_id:
        return
    Membership.objects.update_or_create(
        user=user, company_id=user.company_id,
        defaults={"role": user.role, "is_owner": user.is_company_owner,
                  "status": user.status if user.status in ("active", "pending") else "pending"},
    )


@transaction.atomic
def switch_company(user, company) -> Membership:
    """Torna `company` a empresa ativa. Só empresas onde o utilizador está ATIVO."""
    membership = Membership.objects.select_related("role").get(
        user=user, company=company, status=Membership.Status.ACTIVE
    )
    user.company = company
    user.role = membership.role
    user.is_company_owner = membership.is_owner
    user.status = "active"
    user.save()
    return membership


@transaction.atomic
def add_member(user, company, role=None, is_owner=False, make_active=True) -> Membership:
    """Adiciona o utilizador à empresa (já ativo) e, por omissão, passa a trabalhar nela."""
    membership, _ = Membership.objects.update_or_create(
        user=user, company=company,
        defaults={"role": role, "is_owner": is_owner, "status": Membership.Status.ACTIVE},
    )
    if make_active:
        switch_company(user, company)
    return membership


@transaction.atomic
def remove_member(user, company):
    """Remove o utilizador da empresa. Se era a empresa ativa, passa para outra
    onde esteja ativo (ou fica sem empresa)."""
    Membership.objects.filter(user=user, company=company).delete()
    if user.company_id == company.id:
        other = Membership.objects.filter(user=user, status=Membership.Status.ACTIVE).select_related("company", "role").first()
        if other:
            switch_company(user, other.company)
        else:
            user.company = None
            user.role = None
            user.is_company_owner = False
            user.status = "rejected"
            user.save()
