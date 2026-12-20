from rest_framework import serializers

from accounts.models import PAYMENT_TERMS, Plan
from sales.serializers import SaleItemInputSerializer

from .models import LedgerEntry, Payment, PaymentMethod, Payout


class PlanPaymentSerializer(serializers.Serializer):
    """Entrada do pagamento de plano. Repare que NÃO existe campo de
    preço/valor: o valor é sempre lido do Plan no servidor."""

    plan_id = serializers.IntegerField(required=False)
    plan = serializers.SlugRelatedField(slug_field="slug", queryset=Plan.objects.filter(is_active=True), required=False)
    payment_method = serializers.ChoiceField(choices=PaymentMethod.choices)
    # Meses pagos de uma vez: 1-5, 12 (1 ano) ou 48 (4 anos)
    months = serializers.ChoiceField(choices=[(m, m) for m in PAYMENT_TERMS], default=1)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32)
    return_url = serializers.URLField(required=False, allow_blank=True, max_length=500)

    def validate(self, attrs):
        plan = attrs.get("plan")
        if plan is None and attrs.get("plan_id") is not None:
            plan = Plan.objects.filter(pk=attrs["plan_id"], is_active=True).first()
        if plan is None:
            raise serializers.ValidationError({"plan": "Plano inválido ou indisponível."})
        attrs["plan_obj"] = plan
        return attrs


class PaymentSerializer(serializers.ModelSerializer):
    plan_name = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = ["id", "payment_id", "kind", "plan", "plan_name", "sale", "method", "status", "amount",
                  "currency", "months", "period_days", "platform_fee", "company_net", "reference", "checkout_url", "created_at", "paid_at"]
        read_only_fields = fields

    def get_plan_name(self, obj):
        return obj.plan.name if obj.plan_id else None


class SalePaymentSerializer(serializers.Serializer):
    """Entrada do pagamento de uma venda por Debito Pay. Não há campo de valor:
    o total é calculado no servidor a partir dos produtos."""

    items = SaleItemInputSerializer(many=True)
    payment_method = serializers.ChoiceField(choices=PaymentMethod.choices)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32)  # telefone de quem paga
    customer_phone = serializers.CharField(required=False, allow_blank=True, max_length=32)  # para o SMS
    customer_email = serializers.EmailField(required=False, allow_blank=True)
    return_url = serializers.URLField(required=False, allow_blank=True, max_length=500)

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError("A venda precisa ter ao menos um item.")
        return items


class PayoutRequestSerializer(serializers.Serializer):
    company_id = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=1)
    phone = serializers.CharField(max_length=32)


class PayoutSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source="company.name", read_only=True)

    class Meta:
        model = Payout
        fields = ["id", "company", "company_name", "amount", "currency", "phone", "reference",
                  "status", "provider_reference", "created_at"]
        read_only_fields = fields


class LedgerEntrySerializer(serializers.ModelSerializer):
    company_name = serializers.SerializerMethodField()

    class Meta:
        model = LedgerEntry
        fields = ["id", "kind", "amount", "currency", "note", "company", "company_name", "created_at"]
        read_only_fields = fields

    def get_company_name(self, obj):
        return obj.company.name if obj.company_id else "Plataforma"
