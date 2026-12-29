from rest_framework import serializers

from .models import MaintenanceRecord


class MaintenanceSerializer(serializers.ModelSerializer):
    class Meta:
        model = MaintenanceRecord
        fields = ["id", "item", "customer_name", "customer_phone", "problem", "solution", "severity",
                  "resolved", "refund_required", "refund_amount", "refunded_at", "created_at"]
        read_only_fields = ["refunded_at", "created_at"]

    def validate(self, attrs):
        def value(name, default):
            return attrs.get(name, getattr(self.instance, name, default))

        required = value("refund_required", False)
        severity = value("severity", "normal")
        amount = value("refund_amount", 0)

        if self.instance and self.instance.refunded_at:
            for name in ("severity", "refund_required", "refund_amount"):
                if name in attrs and attrs[name] != getattr(self.instance, name):
                    raise serializers.ValidationError({name: "O reembolso já foi pago e não pode ser alterado."})
        if required and severity != "serious":
            raise serializers.ValidationError({"refund_required": "Só falhas graves têm reembolso."})
        if required and amount <= 0:
            raise serializers.ValidationError({"refund_amount": "Indique o valor a reembolsar."})
        if value("resolved", False) and not value("solution", "").strip():
            raise serializers.ValidationError({"solution": "Descreva a solução antes de marcar como resolvido."})
        if not required:
            attrs["refund_amount"] = 0
        return attrs
