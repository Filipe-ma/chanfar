"""Pagamento de vendas por Debito Pay e respetivo webhook."""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasScreenPermission
from sales.serializers import SaleSerializer

from . import payment_serializers as ser
from .models import Payment, PaymentStatus
from .services.confirmation import reconcile_payment
from .services.debitopay_client import DebitoPayError
from .services.gateway import PaymentValidationError
from .services.sale_payment import SalePaymentService
from .webhooks.receiver import handle_webhook

logger = logging.getLogger("billing")


def _customer_ctx(request) -> dict:
    """IP / navegador / origem do cliente final (enviados ao Debito Pay).
    Atrás do proxy do Render o IP real vem em X-Forwarded-For."""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    ip = forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR", "")
    return {
        "ip": ip,
        "user_agent": request.META.get("HTTP_USER_AGENT", ""),
        "origin": request.META.get("HTTP_ORIGIN", ""),
    }


def _refresh_if_stale(payment):
    """Se o pagamento continua pendente há mais de 20 s sem novidades, pergunta ao
    Debito Pay (check-status) — assim o ecrã não depende só do webhook."""
    if payment.status == PaymentStatus.PENDING and payment.payment_id \
            and timezone.now() - payment.updated_at > timedelta(seconds=20):
        reconcile_payment(payment)
        payment.refresh_from_db()
    return payment


class DebitoPayWebhookView(APIView):
    """POST /api/webhooks/debitopay/ — chamado pelo Debito Pay (sem JWT).
    A autenticidade vem da ASSINATURA, não de um utilizador."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        raw_body = request.body  # corpo BRUTO (a assinatura é sobre ele)
        cfg = settings.DEBITOPAY
        signature = request.META.get(cfg["SIGNATURE_META_KEY"], "")
        timestamp = request.META.get(cfg["TIMESTAMP_META_KEY"], "") if cfg["TIMESTAMP_META_KEY"] else ""
        http_status, body = handle_webhook(raw_body, signature, timestamp)
        return Response(body, status=http_status)



# =====================================================================
# VENDAS DOS CLIENTES DA EMPRESA (POS → Debito Pay)
# =====================================================================
class CreateSalePaymentView(APIView):
    """POST /api/payments/sale/create/ — o caixa cobra uma venda por M-Pesa,
    e-Mola, mKesh ou cartão. O dinheiro entra na conta única da plataforma e o
    razão regista a parte da empresa (valor − comissão)."""

    permission_classes = [HasScreenPermission]  # conta ativa + plano com "pos" + cargo com "pos"
    required_screen = "pos"

    def post(self, request):
        serializer = ser.SalePaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            payment = SalePaymentService().create_sale_payment(
                user=request.user,
                items=data["items"],
                reseller=data["reseller"],
                method=data["payment_method"],
                customer_ctx=_customer_ctx(request),
                payer_phone=data.get("phone", ""),
                customer_phone=data.get("customer_phone", ""),
                customer_email=data.get("customer_email", ""),
                return_url=data.get("return_url", ""),
            )
        except PaymentValidationError as exc:
            return Response({"detail": str(exc), "code": exc.code}, status=status.HTTP_400_BAD_REQUEST)
        except DebitoPayError:
            return Response(
                {"detail": "Não foi possível iniciar o pagamento. Tente novamente.", "code": "provider_error"},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response({
            "success": True, "id": str(payment.id), "payment_id": payment.payment_id,
            "status": payment.status, "checkout_url": payment.checkout_url, "sale_id": payment.sale_id,
            "amount": str(payment.amount),
        }, status=status.HTTP_201_CREATED)


class SalePaymentStatusView(APIView):
    """GET /api/payments/sale/status/?id=<uuid> — estado do pagamento de uma venda
    (e a venda completa quando paga, para imprimir o recibo)."""

    permission_classes = [HasScreenPermission]
    required_screen = "pos"

    def get(self, request):
        payment = None
        try:
            payment = Payment.objects.filter(
                company=request.user.company, id=request.query_params.get("id")
            ).select_related("sale").first()
        except (ValueError, TypeError, ValidationError):
            pass
        if payment is None:
            return Response({"detail": "Pagamento não encontrado."}, status=status.HTTP_404_NOT_FOUND)
        payment = _refresh_if_stale(payment)
        payment.refresh_from_db()
        body = PaymentSerializer(payment).data
        if payment.status == PaymentStatus.SUCCESS and payment.sale_id:
            body["sale_data"] = SaleSerializer(payment.sale).data
        return Response(body)


# =====================================================================
# GANHOS: quanto cada empresa ganha e quanto pertence à plataforma
# =====================================================================
