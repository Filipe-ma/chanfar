from rest_framework import mixins, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasScreenPermission

from .dashboard import build_dashboard
from .models import Sale
from .serializers import SaleCreateSerializer, SaleSerializer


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
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sale = serializer.save()
        return Response(SaleSerializer(sale).data, status=201)


class DashboardView(APIView):
    """GET /api/sales/dashboard/?period=today|yesterday|week|month|year
    KPIs, gráficos e últimas transações REAIS da empresa."""

    permission_classes = [HasScreenPermission]
    required_screen = "dashboard"

    def get(self, request):
        period = request.query_params.get("period", "month")
        return Response(build_dashboard(request.user.company, period))
