from rest_framework import serializers

from .models import Sale, SaleItem
from .services import create_sale, send_sale_confirmation_sms


class SaleItemInputSerializer(serializers.Serializer):
    product_id = serializers.IntegerField()
    qty = serializers.IntegerField(min_value=1)


class SaleItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = SaleItem
        fields = ["id", "product", "barcode", "name", "qty", "unit_price", "tax_amount", "line_total"]


class SaleSerializer(serializers.ModelSerializer):
    items = SaleItemSerializer(many=True, read_only=True)

    class Meta:
        model = Sale
        fields = ["id", "customer_phone", "payment_type", "subtotal", "tax_total",
                  "total", "invoice_number", "payment_status", "created_at", "items"]
        read_only_fields = ["subtotal", "tax_total", "total", "invoice_number", "payment_status", "created_at"]


class SaleCreateSerializer(serializers.Serializer):
    """Venda normal do POS (dinheiro / cartão na maquininha / registo manual).
    A venda paga por Debito Pay usa outro endpoint (/api/payments/sale/create/)."""

    customer_phone = serializers.CharField(required=False, allow_blank=True, max_length=32)
    payment_type = serializers.ChoiceField(choices=Sale.PAYMENT_CHOICES, default="cash")
    items = SaleItemInputSerializer(many=True)

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError("A venda precisa ter ao menos um item.")
        return items

    def create(self, validated_data):
        request = self.context["request"]
        sale = create_sale(
            request.user,
            validated_data["items"],
            payment_type=validated_data.get("payment_type", "cash"),
            customer_phone=validated_data.get("customer_phone", ""),
            payment_status="paid",
        )
        send_sale_confirmation_sms(sale)
        return sale
