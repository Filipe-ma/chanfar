from django.db.models import ProtectedError
from rest_framework import mixins, viewsets
from rest_framework.exceptions import ValidationError

from accounts.permissions import HasScreenPermission

from .models import Supplier, SupplierOrder
from .serializers import SupplierOrderSerializer, SupplierSerializer


class SupplierViewSet(viewsets.ModelViewSet):
    serializer_class = SupplierSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "suppliers"

    def get_queryset(self):
        return Supplier.objects.filter(company=self.request.user.company)

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError:
            raise ValidationError({"detail": "Este fornecedor tem pedidos. Desative-o em vez de eliminar."})


class SupplierOrderViewSet(mixins.CreateModelMixin, mixins.ListModelMixin,
                           mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = SupplierOrderSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "suppliers"

    def get_queryset(self):
        qs = SupplierOrder.objects.filter(company=self.request.user.company)
        return qs.select_related("supplier").prefetch_related("items")

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company, created_by=self.request.user)
