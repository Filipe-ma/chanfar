from django.db.models import Q
from rest_framework import viewsets

from accounts.permissions import HasScreenPermission

from .models import Department, Product, TaxCategory
from .serializers import DepartmentSerializer, ProductSerializer, TaxCategorySerializer


class CompanyScopedModelViewSet(viewsets.ModelViewSet):
    """ModelViewSet base que automaticamente filtra/atribui pela empresa
    do usuário logado - garante isolamento multiempresa em toda a API."""

    def get_queryset(self):
        return self.queryset.model.objects.filter(company=self.request.user.company)

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)


class DepartmentViewSet(CompanyScopedModelViewSet):
    queryset = Department.objects.none()
    serializer_class = DepartmentSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "products"  # departamentos fazem parte da gestão de produtos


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
        return ("products", "pos") if self.action in ("list", "retrieve") else "products"

    def get_queryset(self):
        qs = Product.objects.filter(company=self.request.user.company)
        search = self.request.query_params.get("search")
        if search:
            qs = qs.filter(Q(barcode__icontains=search) | Q(name__icontains=search))
        return qs
