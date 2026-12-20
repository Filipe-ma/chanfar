"""
Serviço de pagamento de PLANO via Debito Pay.

Regras de segurança aplicadas aqui:
  • o preço e a moeda vêm SEMPRE do Plan (preço por método, se existir) — nunca do cliente;
  • só planos ativos podem ser pagos;
  • só contas num estado "pagável" (aprovadas) podem iniciar pagamento;
  • valor mínimo e moeda por método seguem a documentação do Debito Pay;
  • o Payment é gravado ANTES de chamar a API e reutilizado se o utilizador clicar duas vezes;
  • X-Idempotency-Key evita cobrança duplicada no provedor.
"""
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from accounts.models import PAYABLE_STATUSES, PAYMENT_TERMS, term_days

from ..models import Payment, PaymentKind, PaymentStatus
from .debitopay_client import DebitoPayClient, DebitoPayError  # noqa: F401  (DebitoPayError reexportado)
from .gateway import PaymentValidationError, clean_phone, dispatch_payment, validate_method_amount  # noqa: F401

# Um pedido idêntico feito há menos de 10 min reutiliza o pagamento pendente.
REUSE_WINDOW = timedelta(minutes=10)


class PlanPaymentService:
    def __init__(self, client=None):
        self.client = client or DebitoPayClient()

    def create_plan_payment(self, company, user, plan, method, customer_ctx, phone=None, return_url=None, months=1):
        # ---- 1) validações -------------------------------------------------
        if months not in PAYMENT_TERMS:
            raise PaymentValidationError("Período de pagamento inválido.", "invalid_term")
        if not plan.is_active:
            raise PaymentValidationError("Este plano não está disponível.", "plan_inactive")
        if company.account_status not in PAYABLE_STATUSES:
            raise PaymentValidationError("A conta ainda não pode efetuar pagamentos.", "account_not_payable")

        # Preço DESTE método (ex.: M-Pesa 3500, e-Mola 3600). None = método indisponível no plano.
        priced = plan.price_for(method)
        if priced is None:
            raise PaymentValidationError("Este método de pagamento não está disponível para o plano.", "method_unavailable")
        unit_price, currency = priced
        # TOTAL = preço mensal DESTE método × meses (calculado aqui, nunca pelo cliente)
        amount = (unit_price * months).quantize(Decimal("0.01"))
        days = term_days(plan, months)

        payer_phone = clean_phone(phone or user.phone)
        validate_method_amount(method, amount, currency, payer_phone, return_url)

        # ---- 2) reutiliza pagamento pendente idêntico (duplo clique) -------
        recent = Payment.objects.filter(
            company=company, plan=plan, method=method, status=PaymentStatus.PENDING, kind=PaymentKind.PLAN,
            months=months,
            created_at__gte=timezone.now() - REUSE_WINDOW,
        ).first()
        if recent and recent.payment_id:
            return recent

        # ---- 3) grava ANTES de chamar a API; PREÇO vem do Plan ------------
        cfg = settings.DEBITOPAY
        payment = recent or Payment.objects.create(
            company=company, requested_by=user, kind=PaymentKind.PLAN, plan=plan,
            idempotency_key=uuid.uuid4().hex,
            merchant_id=cfg["MERCHANT_ID"],
            method=method, amount=amount, currency=currency, months=months, period_days=days,
            customer_name=user.get_full_name() or user.username,
            customer_email=user.email, customer_phone=payer_phone,
            customer_ip=customer_ctx.get("ip") or None, return_url=return_url or "",
        )
        from .gateway import wallet_code_for

        payment.wallet_code = wallet_code_for(method)
        payment.reference = f"PLAN-{payment.id.hex[:12].upper()}"
        payment.save(update_fields=["wallet_code", "reference"])

        # ---- 4) envia ao Debito Pay e guarda a resposta ---------------------
        return dispatch_payment(self.client, payment, "plan_subscription", customer_ctx, payer_phone, return_url or "")
