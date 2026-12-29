from django.db import transaction
from rest_framework import mixins, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasScreenPermission

from .dashboard import build_dashboard
from .idempotency import IdempotentCreateMixin
from .models import OnlineOrder, Quotation, Sale, SyncReceipt, Offer
from .serializers import OnlineOrderSerializer, QuotationSerializer, SaleCreateSerializer, SaleSerializer, OfferSerializer


class SaleViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [HasScreenPermission]

    @property
    def required_screen(self):
        # Vender exige "pos"; consultar o histórico serve a "transactions" ou "pos".
        return "pos" if self.action == "create" else ("transactions", "pos")

    def get_queryset(self):
        return Sale.objects.filter(company=self.request.user.company)

    def get_serializer_class(self):
        if self.action == "create":
            return SaleCreateSerializer
        return SaleSerializer

    def create(self, request, *args, **kwargs):
        client_uuid = str(request.data.get("client_uuid") or "")
        with transaction.atomic():
            receipt = None
            if client_uuid:
                receipt, new = SyncReceipt.objects.get_or_create(
                    company=request.user.company, key=f"sale:{client_uuid}"[:120])
                if not new:  # reenvio de uma venda já registada
                    sale = self.get_queryset().get(pk=receipt.object_id)
                    return Response(SaleSerializer(sale).data, status=200)
            # se a validação falhar, o recibo é desfeito com a transação
            serializer = self.get_serializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            sale = serializer.save()
            if receipt:
                receipt.object_id = sale.pk
                receipt.save(update_fields=["object_id"])
        return Response(SaleSerializer(sale).data, status=201)


class OnlineOrderViewSet(IdempotentCreateMixin, viewsets.ModelViewSet):
    serializer_class = OnlineOrderSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "online_orders"

    def get_queryset(self):
        qs = OnlineOrder.objects.filter(company=self.request.user.company)
        status = self.request.query_params.get("status")
        if status in ("pending", "resolved"):
            qs = qs.filter(resolved=status == "resolved")
        return qs

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company, created_by=self.request.user)


class QuotationViewSet(IdempotentCreateMixin, viewsets.ModelViewSet):
    serializer_class = QuotationSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "quotations"

    def get_queryset(self):
        return Quotation.objects.filter(company=self.request.user.company).prefetch_related("items")

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company, created_by=self.request.user)


class DashboardView(APIView):
    """GET /api/sales/dashboard/?period=today|yesterday|week|month|year
    KPIs, gráficos e últimas transações REAIS da empresa."""

    permission_classes = [HasScreenPermission]
    required_screen = "dashboard"

    def get(self, request):
        period = request.query_params.get("period", "month")
        return Response(build_dashboard(request.user.company, period))


class OfferViewSet(IdempotentCreateMixin, viewsets.ModelViewSet):
    serializer_class = OfferSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "marketplace"

    def get_queryset(self):
        return Offer.objects.filter(company=self.request.user.company)

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)
