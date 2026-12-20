"""
Payout: a plataforma paga a uma empresa o saldo que lhe deve (B2C M-Pesa).

Segurança financeira:
  • só o superadmin pede;
  • o valor é DEBITADO do razão da empresa ANTES de falar com o provedor (reserva),
    com a linha da empresa travada — dois payouts simultâneos não gastam o mesmo saldo;
  • se o provedor falhar, o débito é revertido (payout_reversal).
"""
import uuid
from decimal import Decimal

from django.db import transaction

from accounts.models import Company

from ..models import LedgerKind, Payout
from . import ledger
from .debitopay_client import DebitoPayClient, DebitoPayError
from .gateway import MIN_AMOUNT, PaymentValidationError, clean_phone, wallet_code_for


class PayoutService:
    def __init__(self, client=None):
        self.client = client or DebitoPayClient()

    def create_payout(self, admin_user, company_id, amount, phone):
        amount = Decimal(str(amount)).quantize(Decimal("0.01"))
        phone = clean_phone(phone)
        if amount < MIN_AMOUNT["mpesa"]:
            raise PaymentValidationError("Valor abaixo do mínimo.", "amount_below_minimum")
        if len(phone) < 9:
            raise PaymentValidationError("Telefone inválido.", "invalid_phone")
        if not wallet_code_for("mpesa"):
            raise PaymentValidationError("Carteira M-Pesa não configurada.", "method_unavailable")

        with transaction.atomic():
            company = Company.objects.select_for_update().get(pk=company_id)  # trava: evita corrida
            balance = ledger.company_balance(company, "MZN")
            if amount > balance:
                raise PaymentValidationError(f"Saldo insuficiente (disponível: {balance} MZN).", "insufficient_balance")
            payout = Payout.objects.create(
                company=company, requested_by=admin_user, amount=amount, currency="MZN",
                phone=phone, reference=f"PAYOUT-{uuid.uuid4().hex[:12].upper()}",
            )
            ledger.post(f"payout:{payout.id}:debit", LedgerKind.PAYOUT, -amount, "MZN",
                        company=company, payout=payout, note=f"Payout {payout.reference}")

        try:
            response = self.client.payout_mpesa({
                "payment_method": "mpesa", "wallet_code": wallet_code_for("mpesa"),
                "amount": float(amount), "phone": phone, "reference": payout.reference,
            })
        except DebitoPayError as exc:
            self._fail(payout, {"error": str(exc), "status_code": exc.status_code, "body": exc.body})
            raise

        if response.get("success") is False:
            self._fail(payout, response)
            raise DebitoPayError("Payout recusado", body=response)

        payout.status = Payout.Status.SUCCESS
        payout.provider_reference = str(response.get("providerReference") or response.get("transactionReference") or "")
        payout.raw_response = response
        payout.save(update_fields=["status", "provider_reference", "raw_response"])
        return payout

    @staticmethod
    def _fail(payout, raw):
        """Provedor recusou: marca falhado e devolve o valor ao saldo da empresa."""
        payout.status = Payout.Status.FAILED
        payout.raw_response = raw
        payout.save(update_fields=["status", "raw_response"])
        ledger.post(f"payout:{payout.id}:reversal", LedgerKind.PAYOUT_REVERSAL, payout.amount, payout.currency,
                    company=payout.company, payout=payout, note=f"Payout {payout.reference} revertido")
