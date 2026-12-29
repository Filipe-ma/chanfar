from django.db.models import ProtectedError, Q
from django.http import HttpResponse
from rest_framework.parsers import MultiPartParser
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from accounts.permissions import HasScreenPermission
from sales.idempotency import IdempotentCreateMixin

from .spreadsheet import export_products, import_products
from .models import Category, Product, StockUnit, TaxCategory, Warehouse
from .serializers import (CategorySerializer, ProductSerializer, StockUnitSerializer, TaxCategorySerializer,
                          WarehouseSerializer)


class CompanyScopedModelViewSet(viewsets.ModelViewSet):
    """ModelViewSet base que automaticamente filtra/atribui pela empresa
    do usuário logado - garante isolamento multiempresa em toda a API."""

    def get_queryset(self):
        return self.queryset.model.objects.filter(company=self.request.user.company)

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)


class CategoryViewSet(CompanyScopedModelViewSet):
    queryset = Category.objects.none()
    serializer_class = CategorySerializer
    permission_classes = [HasScreenPermission]
    required_screen = "products"  # categorias fazem parte da gestão de produtos


class TaxCategoryViewSet(CompanyScopedModelViewSet):
    queryset = TaxCategory.objects.none()
    serializer_class = TaxCategorySerializer
    permission_classes = [HasScreenPermission]
    required_screen = "products"


class ProductViewSet(CompanyScopedModelViewSet):
    queryset = Product.objects.none()
    serializer_class = ProductSerializer
    permission_classes = [HasScreenPermission]

    @property
    def required_screen(self):
        # Ler/pesquisar produtos também serve ao POS (o caixa precisa de os procurar);
        # criar/editar/eliminar exige a gestão de produtos.
        if self.action == "reseller_price":
            return ("products", "promotions")
        if self.action in ("list", "retrieve"):
            return ("products", "pos", "promotions")
        return "products"

    def get_queryset(self):
        qs = Product.objects.filter(company=self.request.user.company)
        search = self.request.query_params.get("search")
        if search:
            qs = qs.filter(Q(barcode__icontains=search) | Q(name__icontains=search))
        return qs

    @action(detail=False, methods=["get"])
    def export(self, request):
        response = HttpResponse(
            export_products(self.get_queryset()),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = 'attachment; filename="inventario.xlsx"'
        return response

    @action(detail=False, methods=["post"], url_path="import", parser_classes=[MultiPartParser])
    def import_file(self, request):
        return Response(import_products(request.FILES.get("file"), request.user.company))

    @action(detail=True, methods=["patch"], url_path="reseller-price")
    def reseller_price(self, request, pk=None):
        """Altera só o preço de revendedor (ecrã Promoções)."""
        product = self.get_object()
        value = request.data.get("reseller_price")
        serializer = self.get_serializer(
            product, data={"reseller_price": value if value != "" else None}, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class WarehouseViewSet(CompanyScopedModelViewSet):
    queryset = Warehouse.objects.none()
    serializer_class = WarehouseSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "warehouses"

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError:
            raise ValidationError({"detail": "O armazém ainda tem unidades. Mova-as primeiro."})


class StockUnitViewSet(IdempotentCreateMixin, CompanyScopedModelViewSet):
    queryset = StockUnit.objects.none()
    serializer_class = StockUnitSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "warehouses"

    def get_queryset(self):
        return super().get_queryset().select_related("warehouse")
