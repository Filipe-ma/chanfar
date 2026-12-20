"""
Peças comuns do envio de pagamentos ao Debito Pay (usadas pelo pagamento de
PLANO e pelo pagamento de VENDA):
  • regras da documentação: valor mínimo e moeda por método;
  • carteira (wallet_code) por método;
  • validação de telefone e return_url;
  • envio ao orchestrator e gravação da resposta.
"""
import re
from decimal import Decimal
from urllib.parse import urlparse

from django.conf import settings

from ..models import MOBILE_METHODS, REDIRECT_METHODS, PaymentMethod, PaymentStatus
from .debitopay_client import DebitoPayError


class PaymentValidationError(Exception):
    """Pedido inválido (conta/plano/método/telefone/URL/valor). Vira HTTP 400."""

    def __init__(self, message, code="invalid_payment"):
        super().__init__(message)
        self.code = code


# Valores mínimos por transação (documentação Debito Pay)
MIN_AMOUNT = {
    PaymentMethod.MPESA: Decimal("10"),
    PaymentMethod.MKESH: Decimal("10"),
    PaymentMethod.EMOLA: Decimal("50"),
    PaymentMethod.VISA_MC: Decimal("50"),
    PaymentMethod.PAYFAST: Decimal("5"),  # em ZAR
}
# Moeda aceite por método (PayFast só ZAR; os outros MZN)
METHOD_CURRENCY = {
    PaymentMethod.MPESA: "MZN", PaymentMethod.EMOLA: "MZN", PaymentMethod.MKESH: "MZN",
    PaymentMethod.VISA_MC: "MZN", PaymentMethod.PAYFAST: "ZAR",
}
# Métodos aceites nas vendas dos clientes das empresas (sempre em MZN)
SALE_METHODS = (PaymentMethod.MPESA, PaymentMethod.EMOLA, PaymentMethod.MKESH, PaymentMethod.VISA_MC)


def clean_phone(phone: str) -> str:
    """Só dígitos. A documentação aceita +258XXXXXXXXX, 258XXXXXXXXX e 84/82XXXXXXX."""
    return re.sub(r"\D", "", phone or "")


def validate_return_url(url: str):
    """Evita open-redirect: o return_url tem de ser de uma origem permitida."""
    parsed = urlparse(url or "")
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if parsed.scheme not in ("http", "https") or origin not in settings.PAYMENT_RETURN_ALLOWED_ORIGINS:
        raise PaymentValidationError("return_url não permitido.", "invalid_return_url")


def wallet_code_for(method: str) -> str:
    """Carteira a usar para o método (WALLET_CODES[método] ou WALLET_CODE)."""
    cfg = settings.DEBITOPAY
    return cfg["WALLET_CODES"].get(method) or cfg["WALLET_CODE"]


def validate_method_amount(method: str, amount: Decimal, currency: str, phone: str, return_url: str):
    """Valida método, moeda, valor mínimo, telefone e return_url."""
    if method not in PaymentMethod.values:
        raise PaymentValidationError("Método de pagamento inválido.", "invalid_method")
    if METHOD_CURRENCY[method] != currency:
        raise PaymentValidationError(f"{method} só aceita {METHOD_CURRENCY[method]}.", "invalid_currency")
    if amount < MIN_AMOUNT[method]:
        raise PaymentValidationError(
            f"Valor abaixo do mínimo para este método ({MIN_AMOUNT[method]} {currency}).", "amount_below_minimum"
        )
    if not wallet_code_for(method):
        raise PaymentValidationError("Este método de pagamento não está configurado.", "method_unavailable")
    if method in MOBILE_METHODS and len(clean_phone(phone)) < 9:
        raise PaymentValidationError("Informe um número de telefone válido.", "invalid_phone")
    if method in REDIRECT_METHODS:
        validate_return_url(return_url)


def dispatch_payment(client, payment, source, customer_ctx, payer_phone="", return_url=""):
    """Envia o pagamento ao orchestrator e grava a resposta.

    • Falha de comunicação → marca o pagamento como falhado e relança o erro.
    • M-Pesa responde SÍNCRONO com status="success" (documentação): confirmamos
      logo, pelo mesmo caminho do webhook (idempotente), sem esperar o callback.
    • e-Mola/mKesh ficam "pending" até ao webhook; cartões devolvem checkout_url.
    """
    from .confirmation import confirm_by_pk, fail_by_pk  # import tardio: evita ciclo

    cfg = settings.DEBITOPAY
    payload = {
        "action": "process",
        "payment_method": payment.method,
        "merchant_id": cfg["MERCHANT_ID"],
        "wallet_code": wallet_code_for(payment.method),
        "amount": float(payment.amount),
        "currency": payment.currency,
        "source": source,
        # `source_id` = o NOSSO id do pagamento (fica ligado ao registo do lado do provedor)
        "source_id": str(payment.id),
        "reference": payment.reference,
        "customer_name": payment.customer_name,
        "customer_email": payment.customer_email,
        "customer_phone": payer_phone,
    }
    if payment.method in MOBILE_METHODS:
        payload["phone"] = payer_phone
    if payment.method in REDIRECT_METHODS:
        payload["return_url"] = return_url

    try:
        response = client.post(
            "/payment-orchestrator", payload,
            idempotency_key=payment.idempotency_key, customer_ctx=customer_ctx,
        )
    except DebitoPayError as exc:
        payment.raw_response = {"error": str(exc), "status_code": exc.status_code, "body": exc.body}
        payment.save(update_fields=["raw_response"])
        fail_by_pk(payment.pk, PaymentStatus.FAILED)
        raise

    payment.payment_id = response.get("payment_id") or payment.payment_id
    payment.provider_reference = response.get("transactionId", "") or response.get("reference", "") or ""
    payment.checkout_url = response.get("checkout_url", "") or ""
    payment.raw_response = response
    payment.save()

    provider_status = response.get("status")
    if provider_status == "success":
        confirm_by_pk(payment.pk)
    elif provider_status in ("failed", "expired"):
        fail_by_pk(payment.pk, PaymentStatus.EXPIRED if provider_status == "expired" else PaymentStatus.FAILED)
    payment.refresh_from_db()
    return payment
