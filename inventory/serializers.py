from rest_framework import serializers

from .models import Department, Product, TaxCategory


class DepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ["id", "name"]


class TaxCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = TaxCategory
        fields = ["id", "name", "percentage"]


class ProductSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)
    tax_name = serializers.CharField(source="tax_category.name", read_only=True)

    class Meta:
        model = Product
        fields = ["id", "barcode", "name", "sales_price", "cost_price", "qty",
                  "department", "department_name", "tax_category", "tax_name",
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
