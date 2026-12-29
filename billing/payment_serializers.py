from rest_framework import serializers

from sales.serializers import SaleItemInputSerializer

from .models import PaymentMethod


class SalePaymentSerializer(serializers.Serializer):
    """Entrada do pagamento de uma venda por Debito Pay. Não há campo de valor:
    o total é calculado no servidor a partir dos produtos."""

    items = SaleItemInputSerializer(many=True)
    reseller = serializers.BooleanField(default=False)
    payment_method = serializers.ChoiceField(choices=PaymentMethod.choices)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32)  # telefone de quem paga
    customer_phone = serializers.CharField(required=False, allow_blank=True, max_length=32)  # para o SMS
    customer_email = serializers.EmailField(required=False, allow_blank=True)
    return_url = serializers.URLField(required=False, allow_blank=True, max_length=500)

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError("A venda precisa ter ao menos um item.")
        return items
