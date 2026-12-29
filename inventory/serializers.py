from rest_framework import serializers

from .models import Category, Product, StockUnit, TaxCategory, Warehouse


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name"]


class TaxCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = TaxCategory
        fields = ["id", "name", "percentage"]


class ProductSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    tax_name = serializers.CharField(source="tax_category.name", read_only=True)
    tax_rate = serializers.DecimalField(source="tax_category.percentage", max_digits=6, decimal_places=3, read_only=True)
    reseller_price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0, allow_null=True, required=False)

    class Meta:
        model = Product
        fields = ["id", "barcode", "name", "sales_price", "reseller_price", "cost_price", "qty",
                  "category", "category_name", "tax_category", "tax_name", "tax_rate",
                  "description", "is_active", "created_at"]

    def validate(self, attrs):
        request = self.context["request"]
        company = request.user.company
        barcode = attrs.get("barcode", getattr(self.instance, "barcode", None))
        qs = Product.objects.filter(company=company, barcode=barcode)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError({"barcode": "Já existe um produto com este código de barras."})
        return attrs


def _unique_in_company(serializer, field, value, message):
    qs = serializer.Meta.model.objects.filter(
        company=serializer.context["request"].user.company, **{f"{field}__iexact": value})
    if serializer.instance:
        qs = qs.exclude(pk=serializer.instance.pk)
    if qs.exists():
        raise serializers.ValidationError(message)
    return value


class WarehouseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Warehouse
        fields = ["id", "name", "address"]

    def validate_name(self, value):
        return _unique_in_company(self, "name", value, "Já existe um armazém com este nome.")


class StockUnitSerializer(serializers.ModelSerializer):
    warehouse_name = serializers.CharField(source="warehouse.name", read_only=True, default="")

    class Meta:
        model = StockUnit
        fields = ["id", "code", "name", "warehouse", "warehouse_name", "location", "state", "notes", "updated_at"]

    def validate_code(self, value):
        return _unique_in_company(self, "code", value, "Já existe uma unidade com este código.")

    def validate_warehouse(self, warehouse):
        if warehouse and warehouse.company_id != self.context["request"].user.company_id:
            raise serializers.ValidationError("Armazém inválido.")
        return warehouse

    def validate(self, attrs):
        def value(name):
            return attrs.get(name, getattr(self.instance, name, None))

        if not value("warehouse") and not (value("location") or "").strip():
            raise serializers.ValidationError({"location": "Indique o armazém ou a localização."})
        return attrs
