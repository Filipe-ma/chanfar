from django.db import transaction
from rest_framework import serializers

from .models import Offer, OnlineOrder, Quotation, QuotationItem, Sale, SaleItem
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
                  "total", "invoice_number", "payment_status", "is_reseller", "created_at", "items"]
        read_only_fields = ["subtotal", "tax_total", "total", "invoice_number", "payment_status", "is_reseller", "created_at"]


class SaleCreateSerializer(serializers.Serializer):
    """Venda normal do POS (dinheiro / cartão na maquininha / registo manual).
    A venda paga por Debito Pay usa outro endpoint (/api/payments/sale/create/)."""

    customer_phone = serializers.CharField(required=False, allow_blank=True, max_length=32)
    payment_type = serializers.ChoiceField(choices=Sale.PAYMENT_CHOICES, default="cash")
    reseller = serializers.BooleanField(default=False)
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
            reseller=validated_data.get("reseller", False),
        )
        transaction.on_commit(lambda: send_sale_confirmation_sms(sale))
        return sale


class OnlineOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = OnlineOrder
        fields = ["id", "customer_name", "customer_phone", "description", "social_network",
                  "is_paid", "resolved", "created_at"]
        read_only_fields = ["created_at"]


class QuotationItemSerializer(serializers.ModelSerializer):
    qty = serializers.IntegerField(min_value=1, max_value=1_000_000)
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)

    class Meta:
        model = QuotationItem
        fields = ["description", "qty", "unit_price"]


class QuotationSerializer(serializers.ModelSerializer):
    items = QuotationItemSerializer(many=True)
    total = serializers.SerializerMethodField()

    class Meta:
        model = Quotation
        fields = ["id", "customer_name", "customer_phone", "valid_until", "notes", "status",
                  "items", "total", "created_at"]
        read_only_fields = ["created_at"]

    def get_total(self, obj):
        return f"{sum(i.qty * i.unit_price for i in obj.items.all()):.2f}"

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError("Adicione pelo menos um artigo.")
        return items

    @transaction.atomic
    def create(self, validated_data):
        items = validated_data.pop("items")
        quotation = Quotation.objects.create(**validated_data)
        self._save_items(quotation, items)
        return quotation

    @transaction.atomic
    def update(self, instance, validated_data):
        items = validated_data.pop("items", None)
        instance = super().update(instance, validated_data)
        if items is not None:
            instance.items.all().delete()
            self._save_items(instance, items)
            instance._prefetched_objects_cache = {}
        return instance

    def _save_items(self, quotation, items):
        QuotationItem.objects.bulk_create([QuotationItem(quotation=quotation, **i) for i in items])


class OfferSerializer(serializers.ModelSerializer):
    class Meta:
        model = Offer
        fields = ["id", "title", "offer_type", "description", "price", "quantity", "contact", "active", "created_at"]
