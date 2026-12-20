"""
Razão (ledger): regista de QUEM é cada parte do dinheiro que entra na conta
única do Debito Pay. Todas as escritas são idempotentes pelo campo `ref`.
"""
from decimal import Decimal

from django.db.models import Sum

from ..models import LedgerEntry, LedgerKind

ZERO = Decimal("0.00")


def post(ref, kind, amount, currency, company=None, payment=None, payout=None, note=""):
    """Cria um lançamento se ainda não existir (idempotente). `company=None` =
    plataforma. Devolve True se criou, False se já existia."""
    _, created = LedgerEntry.objects.get_or_create(
        ref=ref,
        defaults=dict(kind=kind, amount=amount, currency=currency, company=company,
                      payment=payment, payout=payout, note=note[:200]),
    )
    return created


def company_balance(company, currency="MZN") -> Decimal:
    """Quanto a plataforma DEVE à empresa (soma dos seus lançamentos)."""
    total = LedgerEntry.objects.filter(company=company, currency=currency).aggregate(t=Sum("amount"))["t"]
    return total or ZERO


def platform_total(currency="MZN") -> Decimal:
    """Quanto pertence à plataforma (planos + comissões)."""
    total = LedgerEntry.objects.filter(company__isnull=True, currency=currency).aggregate(t=Sum("amount"))["t"]
    return total or ZERO


def reverse_payment(payment, note="Reembolso"):
    """Estorna TODOS os lançamentos de um pagamento (reembolso)."""
    for entry in payment.ledger_entries.exclude(kind=LedgerKind.REFUND):
        post(
            ref=f"{entry.ref}:refund", kind=LedgerKind.REFUND, amount=-entry.amount,
            currency=entry.currency, company=entry.company, payment=payment, note=note,
        )
