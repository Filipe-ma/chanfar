"""Endpoints de pagamento do plano + webhook do Debito Pay."""
import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from datetime import timedelta

from django.db.models import Count, Sum
from django.utils import timezone

from accounts.models import Company
from accounts.permissions import HasScreenPermission, IsCompanyOwner, IsSuperAdmin
from sales.serializers import SaleSerializer

from . import payment_serializers as ser
from .models import LedgerEntry, LedgerKind, Payment, PaymentKind, PaymentStatus, Payout
from .payment_serializers import PaymentSerializer, PlanPaymentSerializer
from .services import ledger
from .services.confirmation import reconcile_payment
from .services.debitopay_client import DebitoPayClient, DebitoPayError
from .services.payout import PayoutService
from .services.plan_payment import PaymentValidationError, PlanPaymentService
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


class CreatePlanPaymentView(APIView):
    """POST /api/payments/plan/create/ — o dono inicia o pagamento do plano."""

    permission_classes = [IsCompanyOwner]  # funciona mesmo com a conta ainda não ativa

    def post(self, request):
        serializer = PlanPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            payment = PlanPaymentService().create_plan_payment(
                company=request.user.company,
                user=request.user,
                plan=data["plan_obj"],
                method=data["payment_method"],
                customer_ctx=_customer_ctx(request),
                phone=data.get("phone"),
                return_url=data.get("return_url"),
                months=int(data["months"]),
            )
        except PaymentValidationError as exc:
            return Response({"detail": str(exc), "code": exc.code}, status=status.HTTP_400_BAD_REQUEST)
        except DebitoPayError:
            return Response(
                {"detail": "Não foi possível iniciar o pagamento. Tente novamente.", "code": "provider_error"},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response({
            "success": True,
            "id": str(payment.id),
            "payment_id": payment.payment_id,
            "status": payment.status,
            "checkout_url": payment.checkout_url,
        }, status=status.HTTP_201_CREATED)


class PaymentStatusView(APIView):
    """GET /api/payments/status/?id=<uuid>  → estado de um pagamento da empresa.
    Sem `id`, devolve os últimos pagamentos. O estado final vem do WEBHOOK."""

    permission_classes = [IsCompanyOwner]

    def get(self, request):
        qs = Payment.objects.filter(company=request.user.company).select_related("plan")
        wanted = request.query_params.get("id") or request.query_params.get("payment_id")
        if wanted:
            payment = None
            try:
                payment = qs.filter(id=wanted).first()
            except (ValueError, TypeError, ValidationError):
                pass
            payment = payment or qs.filter(payment_id=wanted).first()
            if payment is None:
                return Response({"detail": "Pagamento não encontrado."}, status=status.HTTP_404_NOT_FOUND)
            payment = _refresh_if_stale(payment)
            return Response(PaymentSerializer(payment).data)
        return Response(PaymentSerializer(qs[:20], many=True).data)


class WalletBalanceView(APIView):
    """GET /api/payments/wallet-balance/ — saldo da carteira da PLATAFORMA no
    Debito Pay. Só superadmin. ⚠️ Caminho do endpoint a confirmar na doc."""

    permission_classes = [IsSuperAdmin]

    def get(self, request):
        try:
            data = DebitoPayClient().get("/wallet-balance", params={"wallet_code": settings.DEBITOPAY["WALLET_CODE"]})
        except DebitoPayError:
            return Response({"detail": "Não foi possível consultar o saldo."}, status=status.HTTP_502_BAD_GATEWAY)
        return Response(data)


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
                company=request.user.company, kind=PaymentKind.SALE, id=request.query_params.get("id")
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
def _money(value):
    return str(value or 0)


class CompanyEarningsView(APIView):
    """GET /api/payments/earnings/?days=30 — o DONO vê o que recebeu dos seus
    clientes por Debito Pay: bruto, comissão da plataforma, líquido, o que já lhe
    foi pago (payouts) e o saldo que a plataforma ainda lhe deve."""

    permission_classes = [IsCompanyOwner]

    def get(self, request):
        company = request.user.company
        try:
            days = max(1, min(int(request.query_params.get("days", 30)), 366))
        except ValueError:
            days = 30
        since = timezone.now() - timedelta(days=days)

        sales = Payment.objects.filter(company=company, kind=PaymentKind.SALE, status=PaymentStatus.SUCCESS,
                                       paid_at__gte=since)
        totals = sales.aggregate(gross=Sum("amount"), fees=Sum("platform_fee"), net=Sum("company_net"), n=Count("id"))
        by_method = [
            {"method": r["method"], "gross": _money(r["gross"]), "net": _money(r["net"]), "count": r["n"]}
            for r in sales.values("method").annotate(gross=Sum("amount"), net=Sum("company_net"), n=Count("id"))
        ]
        paid_out = LedgerEntry.objects.filter(
            company=company, kind__in=[LedgerKind.PAYOUT, LedgerKind.PAYOUT_REVERSAL]
        ).aggregate(t=Sum("amount"))["t"] or 0
        recent = LedgerEntry.objects.filter(company=company)[:30]

        return Response({
            "currency": "MZN",
            "days": days,
            "balance": _money(ledger.company_balance(company)),  # o que a plataforma deve à empresa
            "gross_received": _money(totals["gross"]),
            "platform_fees": _money(totals["fees"]),
            "net_received": _money(totals["net"]),
            "sales_count": totals["n"] or 0,
            "paid_out": _money(-paid_out),
            "by_method": by_method,
            "recent": ser.LedgerEntrySerializer(recent, many=True).data,
        })


class PlatformFinanceView(APIView):
    """GET /api/payments/platform-finance/ — SÓ superadmin. Quanto pertence à
    plataforma (planos + comissões), quanto deve a cada empresa, e a conferência
    com o saldo real da carteira no Debito Pay."""

    permission_classes = [IsSuperAdmin]

    def get(self, request):
        currency = "MZN"
        entries = LedgerEntry.objects.all()

        def total(**filters):
            return entries.filter(**filters).aggregate(t=Sum("amount"))["t"] or 0

        plan_revenue = total(company__isnull=True, kind=LedgerKind.PLAN_REVENUE, currency=currency)
        fees = total(company__isnull=True, kind=LedgerKind.SALE_FEE, currency=currency)
        refunds_platform = total(company__isnull=True, kind=LedgerKind.REFUND, currency=currency)
        platform_total = ledger.platform_total(currency)
        owed = total(company__isnull=False, currency=currency)

        # por empresa (só as que têm movimento)
        rows = []
        for c in Company.objects.filter(ledger_entries__isnull=False).distinct():
            ce = entries.filter(company=c, currency=currency)
            rows.append({
                "company_id": c.id, "company_name": c.name,
                "gross_sales": _money(Payment.objects.filter(company=c, kind=PaymentKind.SALE,
                                                             status=PaymentStatus.SUCCESS).aggregate(t=Sum("amount"))["t"]),
                "fees": _money(Payment.objects.filter(company=c, kind=PaymentKind.SALE,
                                                      status=PaymentStatus.SUCCESS).aggregate(t=Sum("platform_fee"))["t"]),
                "paid_out": _money(-(ce.filter(kind__in=[LedgerKind.PAYOUT, LedgerKind.PAYOUT_REVERSAL])
                                     .aggregate(t=Sum("amount"))["t"] or 0)),
                "balance": _money(ce.aggregate(t=Sum("amount"))["t"]),
            })
        rows.sort(key=lambda r: float(r["balance"]), reverse=True)

        # ZAR (PayFast) só aparece como receita da plataforma, sem empresas
        zar_revenue = total(company__isnull=True, kind=LedgerKind.PLAN_REVENUE, currency="ZAR")

        # saldo real no Debito Pay (não falha a página se a API estiver em baixo)
        wallet = {"ok": False}
        try:
            data = DebitoPayClient().get("/wallet-balance")
            mzn = sum(float(w.get("balance") or 0) for w in data.get("wallets", []) if w.get("currency") == currency)
            ours = float(platform_total) + float(owed)
            wallet = {"ok": True, "balance_mzn": mzn, "ledger_total_mzn": ours, "difference": round(mzn - ours, 2),
                      "wallets": data.get("wallets", [])}
        except DebitoPayError:
            pass

        return Response({
            "currency": currency,
            "platform": {
                "plan_revenue": _money(plan_revenue), "sale_fees": _money(fees),
                "refunds": _money(refunds_platform), "total": _money(platform_total),
                "plan_revenue_zar": _money(zar_revenue),
            },
            "owed_to_companies": _money(owed),   # soma dos saldos das empresas
            "companies": rows,
            "wallet": wallet,
            "recent_payments": PaymentSerializer(
                Payment.objects.filter(status=PaymentStatus.SUCCESS).select_related("plan")[:15], many=True
            ).data,
        })


class PayoutView(APIView):
    """Payouts (a plataforma paga o saldo a uma empresa por M-Pesa). Só superadmin."""

    permission_classes = [IsSuperAdmin]

    def get(self, request):
        return Response(ser.PayoutSerializer(Payout.objects.select_related("company")[:50], many=True).data)

    def post(self, request):
        serializer = ser.PayoutRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        try:
            payout = PayoutService().create_payout(request.user, d["company_id"], d["amount"], d["phone"])
        except Company.DoesNotExist:
            return Response({"detail": "Empresa não encontrada."}, status=status.HTTP_404_NOT_FOUND)
        except PaymentValidationError as exc:
            return Response({"detail": str(exc), "code": exc.code}, status=status.HTTP_400_BAD_REQUEST)
        except DebitoPayError:
            return Response({"detail": "O provedor recusou o payout. O valor foi devolvido ao saldo da empresa.",
                             "code": "provider_error"}, status=status.HTTP_502_BAD_GATEWAY)
        return Response(ser.PayoutSerializer(payout).data, status=status.HTTP_201_CREATED)
