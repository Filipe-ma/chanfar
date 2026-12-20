from django.conf import settings
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import HasScreenPermission
from notifications.tasks import send_sms

from .models import SmsPurchase, SmsWallet
from .serializers import (CreateSmsPurchaseSerializer, SmsPurchaseSerializer,
                           SmsWalletSerializer)


class SmsWalletView(APIView):
    permission_classes = [HasScreenPermission]
    required_screen = "billing_sms"

    def get(self, request):
        wallet, _ = SmsWallet.objects.get_or_create(company=request.user.company)
        return Response({
            **SmsWalletSerializer(wallet).data,
            "price_per_sms": settings.SMS_CREDIT_PRICE,
            "currency": settings.SMS_CREDIT_CURRENCY,
        })


class SmsPurchaseViewSet(mixins.CreateModelMixin, mixins.ListModelMixin,
                          mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [HasScreenPermission]
    required_screen = "billing_sms"

    def get_queryset(self):
        return SmsPurchase.objects.filter(company=self.request.user.company)

    def get_serializer_class(self):
        if self.action == "create":
            return CreateSmsPurchaseSerializer
        return SmsPurchaseSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        purchase = serializer.save()
        return Response(SmsPurchaseSerializer(purchase).data, status=201)

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        """Confirmação manual (staff) do pagamento por mobile money -
        credita a carteira. Vira automático quando o gateway/​webhook do
        provedor de mobile money for conectado."""
        if not request.user.is_staff:
            return Response({"detail": "Apenas a equipe pode confirmar pagamentos."}, status=403)
        purchase = self.get_object()
        purchase.confirm(reviewed_by=request.user)
        send_sms(
            purchase.payer_phone,
            f"Recarga confirmada: {purchase.quantity} créditos de SMS adicionados à sua conta.",
            event="sms_credit_purchased",
            company=purchase.company,
        )
        return Response(SmsPurchaseSerializer(purchase).data)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        if not request.user.is_staff:
            return Response({"detail": "Apenas a equipe pode rejeitar pagamentos."}, status=403)
        purchase = self.get_object()
        purchase.reject(reviewed_by=request.user)
        return Response(SmsPurchaseSerializer(purchase).data)
