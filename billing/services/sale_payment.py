"""
Pagamento de uma VENDA do POS por Debito Pay (o cliente da empresa paga por
M-Pesa, e-Mola, mKesh ou cartão).

O dinheiro entra na conta ÚNICA da plataforma; quando o pagamento é confirmado
o razão (ledger) regista a parte da empresa e a comissão da plataforma.

Fluxo:
  1. cria a venda PENDENTE e reserva o stock (tudo numa transação);
  2. cria o Payment (valor = total da venda, calculado no servidor);
  3. envia ao Debito Pay;
  4. confirmação (webhook / M-Pesa síncrono / reconciliação) → venda "paga";
     falha/expiração → venda "falhou" e o stock volta.
"""
import uuid

from django.conf import settings
from django.db import transaction

from sales.services import create_sale

from ..models import MOBILE_METHODS, Payment, PaymentKind, PaymentMethod
from .debitopay_client import DebitoPayClient, DebitoPayError  # noqa: F401
from .gateway import (SALE_METHODS, PaymentValidationError, clean_phone, dispatch_payment,
                      validate_method_amount, wallet_code_for)


class SalePaymentService:
    def __init__(self, client=None):
        self.client = client or DebitoPayClient()

    def create_sale_payment(self, user, items, method, customer_ctx, payer_phone="", customer_phone="",
                            customer_email="", return_url=""):
        if method not in SALE_METHODS:
            raise PaymentValidationError("Método não disponível para vendas.", "invalid_method")

        payer_phone = clean_phone(payer_phone)
        company = user.company
        cfg = settings.DEBITOPAY

        # 1+2) venda pendente + Payment, na MESMA transação: se a validação do
        #      método/valor falhar, a venda e a reserva de stock são desfeitas.
        with transaction.atomic():
            sale = create_sale(
                user, items,
                payment_type="mobile_money" if method in MOBILE_METHODS else "card",
                customer_phone=customer_phone or payer_phone, payment_status="pending",
            )
            validate_method_amount(method, sale.total, "MZN", payer_phone, return_url)
            payment = Payment.objects.create(
                company=company, requested_by=user, kind=PaymentKind.SALE, sale=sale,
                idempotency_key=uuid.uuid4().hex, merchant_id=cfg["MERCHANT_ID"],
                wallet_code=wallet_code_for(method), method=method,
                amount=sale.total, currency="MZN",
                customer_name=f"Cliente — {company.name}"[:120],
                customer_email=customer_email or company.email or user.email,
                customer_phone=payer_phone, customer_ip=customer_ctx.get("ip") or None,
                return_url=return_url or "",
            )
            payment.reference = f"SALE-{payment.id.hex[:12].upper()}"
            payment.save(update_fields=["reference"])

        # 3) envia ao Debito Pay (fora da transação: não segura locks na rede)
        return dispatch_payment(self.client, payment, "pos_sale", customer_ctx, payer_phone, return_url or "")
