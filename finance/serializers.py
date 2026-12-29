from decimal import Decimal

from django.db.models import Sum
from rest_framework import serializers

from sales.models import Sale
from suppliers.models import Supplier

from .models import (CashMovement, InventoryCount, InventoryCountItem, Payable, SaleReturn,
                     SaleReturnItem)

POSITIVE = {"min_value": Decimal("0.01"), "max_digits": 12, "decimal_places": 2}
NOT_NEGATIVE = {"min_value": Decimal("0"), "max_digits": 12, "decimal_places": 2}


class MovementSerializer(serializers.ModelSerializer):
    amount = serializers.DecimalField(**POSITIVE)

    class Meta:
        model = CashMovement
        fields = ["id", "kind", "description", "amount", "created_at"]


class AmountSerializer(serializers.Serializer):
    amount = serializers.DecimalField(**NOT_NEGATIVE)


class PaymentSerializer(serializers.Serializer):
    amount = serializers.DecimalField(**POSITIVE)


class PayableSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    amount = serializers.DecimalField(**POSITIVE)

    class Meta:
        model = Payable
        fields = ["id", "supplier", "supplier_name", "description", "amount", "paid_amount", "due_date"]
        read_only_fields = ["paid_amount"]

    def validate_supplier(self, supplier: Supplier):
        if supplier.company_id != self.context["request"].user.company_id:
            raise serializers.ValidationError("Fornecedor inválido.")
        return supplier


class ReturnItemSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="sale_item.name", read_only=True)
    qty = serializers.IntegerField(min_value=1)

    class Meta:
        model = SaleReturnItem
        fields = ["sale_item", "qty", "name"]


def returned_qty(sale_item_id) -> int:
    """Quantidade já devolvida ou em análise de um artigo vendido."""
    return SaleReturnItem.objects.filter(sale_item_id=sale_item_id).exclude(
        sale_return__status="rejected").aggregate(n=Sum("qty"))["n"] or 0


class SaleReturnSerializer(serializers.ModelSerializer):
    items = ReturnItemSerializer(many=True)
    invoice_number = serializers.CharField(source="sale.invoice_number", read_only=True)

    class Meta:
        model = SaleReturn
        fields = ["id", "sale", "invoice_number", "reason", "refund_method", "restock", "status",
                  "total", "items", "created_at"]
        read_only_fields = ["status", "total"]

    def validate(self, attrs):
        sale: Sale = attrs["sale"]
        if sale.company_id != self.context["request"].user.company_id or sale.payment_status != "paid":
            raise serializers.ValidationError({"sale": "Venda inválida ou não paga."})
        lines = [i["sale_item"] for i in attrs["items"]]
        if not lines or len({l.pk for l in lines}) != len(lines):
            raise serializers.ValidationError({"items": "Escolha os artigos, sem repetir."})
        total = Decimal("0")
        for item in attrs["items"]:
            line, qty = item["sale_item"], item["qty"]
            if line.sale_id != sale.pk:
                raise serializers.ValidationError({"items": "Artigo de outra venda."})
            if qty > line.qty - returned_qty(line.pk):
                raise serializers.ValidationError({"items": f"Quantidade a mais para {line.name}."})
            total += (line.line_total * qty / line.qty).quantize(Decimal("0.01"))
        attrs["total"] = total
        return attrs


class CountItemSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="product.name", read_only=True)
    barcode = serializers.CharField(source="product.barcode", read_only=True)

    class Meta:
        model = InventoryCountItem
        fields = ["id", "name", "barcode", "expected", "counted"]


class CountSerializer(serializers.ModelSerializer):
    items = CountItemSerializer(many=True, read_only=True)

    class Meta:
        model = InventoryCount
        fields = ["id", "notes", "created_at", "completed_at", "items"]
        read_only_fields = ["completed_at"]
