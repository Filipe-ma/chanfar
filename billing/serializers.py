from decimal import Decimal

from django.conf import settings
from rest_framework import serializers

from .models import SmsPurchase, SmsWallet


class SmsWalletSerializer(serializers.ModelSerializer):
    class Meta:
        model = SmsWallet
        fields = ["balance", "updated_at"]


class SmsPurchaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = SmsPurchase
        fields = ["id", "quantity", "unit_price", "total_amount", "provider",
                  "payer_phone", "reference_code", "status", "created_at", "reviewed_at"]
        read_only_fields = ["unit_price", "total_amount", "status", "created_at", "reviewed_at"]


class CreateSmsPurchaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = SmsPurchase
        fields = ["quantity", "provider", "payer_phone", "reference_code"]

    def validate_quantity(self, value):
        if value < 1:
            raise serializers.ValidationError("A quantidade mínima é 1 crédito.")
        return value

    def create(self, validated_data):
        request = self.context["request"]
        unit_price = Decimal(settings.SMS_CREDIT_PRICE)
        return SmsPurchase.objects.create(
            company=request.user.company,
            requested_by=request.user,
            unit_price=unit_price,
            total_amount=unit_price * validated_data["quantity"],
            **validated_data,
        )
