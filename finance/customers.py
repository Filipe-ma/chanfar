"""Clientes e contas a receber."""
from django.db.models import Q
from django.utils import timezone
from rest_framework import mixins, serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.routers import DefaultRouter

from .models import Customer, CustomerPayment
from .serializers import POSITIVE
from .views import ScopedViewSet


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ["id", "name", "phone", "email", "address", "created_at"]


class PaymentSerializer(serializers.ModelSerializer):
    cliente_nome = serializers.CharField(source="cliente.name", read_only=True)
    cliente_telefone = serializers.CharField(source="cliente.phone", read_only=True)
    valor_total = serializers.DecimalField(**POSITIVE)
    parcela_numero = serializers.IntegerField(min_value=1, max_value=600, default=1)
    total_parcelas = serializers.IntegerField(min_value=1, max_value=600, default=1)
    pago = serializers.SerializerMethodField()

    class Meta:
        model = CustomerPayment
        fields = ["id", "cliente", "cliente_nome", "cliente_telefone", "valor_total", "data_vencimento",
                  "data_pagamento", "parcela_numero", "total_parcelas", "pago"]
        read_only_fields = ["data_pagamento"]

    def get_pago(self, obj):
        return obj.data_pagamento is not None

    def validate(self, attrs):
        if attrs["cliente"].company_id != self.context["request"].user.company_id:
            raise serializers.ValidationError({"cliente": "Cliente inválido."})
        if attrs["parcela_numero"] > attrs["total_parcelas"]:
            raise serializers.ValidationError({"parcela_numero": "A parcela é maior que o total."})
        return attrs


class CustomerViewSet(ScopedViewSet, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                      mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin):
    model = Customer
    serializer_class = CustomerSerializer

    @property
    def required_screen(self):
        if self.action in ("list", "retrieve"):
            return ("customers", "accounts_receivable")
        return "customers"

    def get_queryset(self):
        queryset = super().get_queryset()
        search = self.request.query_params.get("search")
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search) | Q(phone__icontains=search) | Q(email__icontains=search))
        return queryset

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)


class CustomerPaymentViewSet(ScopedViewSet, mixins.CreateModelMixin):
    model = CustomerPayment
    serializer_class = PaymentSerializer
    required_screen = "accounts_receivable"

    def get_queryset(self):
        return super().get_queryset().select_related("cliente")

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)

    def _page(self, queryset):
        return self.get_paginated_response(self.get_serializer(self.paginate_queryset(queryset), many=True).data)

    @action(detail=False)
    def hoje(self, request):
        # inclui os atrasados, para não desaparecerem da lista
        return self._page(self.get_queryset().filter(
            data_pagamento__isnull=True, data_vencimento__lte=timezone.localdate()))

    @action(detail=False)
    def pagos(self, request):
        return self._page(self.get_queryset().filter(data_pagamento__isnull=False)
                          .order_by("-data_pagamento", "-id"))

    @action(detail=False)
    def proximo(self, request):
        customer = request.query_params.get("cliente", "")
        payment = self.get_queryset().filter(
            cliente_id=int(customer), data_pagamento__isnull=True).first() if customer.isdigit() else None
        return Response(self.get_serializer(payment).data if payment else None)

    @action(detail=True, methods=["post"], url_path="marcar-pago")
    def marcar_pago(self, request, pk=None):
        payment = self.get_object()
        # repetir o pedido (fila offline) não muda a data original
        self.get_queryset().filter(pk=payment.pk, data_pagamento__isnull=True).update(
            data_pagamento=timezone.localdate())
        payment.refresh_from_db()
        return Response(self.get_serializer(payment).data)


router = DefaultRouter()
router.register("customers", CustomerViewSet, basename="customer")
router.register("pagamentos", CustomerPaymentViewSet, basename="customer-payment")
urlpatterns = router.urls
