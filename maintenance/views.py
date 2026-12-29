from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from accounts.permissions import HasScreenPermission

from sales.idempotency import IdempotentCreateMixin

from .models import MaintenanceRecord
from .serializers import MaintenanceSerializer


class MaintenanceViewSet(IdempotentCreateMixin, viewsets.ModelViewSet):
    serializer_class = MaintenanceSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "maintenance"

    def get_queryset(self):
        return MaintenanceRecord.objects.filter(company=self.request.user.company)

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company, created_by=self.request.user)

    def perform_destroy(self, instance):
        if instance.refunded_at:
            raise ValidationError({"detail": "Não é possível eliminar um registo já reembolsado."})
        instance.delete()

    @action(detail=True, methods=["post"])
    def refund(self, request, pk=None):
        """Regista que o dinheiro foi devolvido (não movimenta dinheiro)."""
        record = self.get_object()
        updated = self.get_queryset().filter(
            pk=record.pk, refund_required=True, refunded_at__isnull=True
        ).update(refunded_at=timezone.now(), refunded_by=request.user)
        if not updated:
            raise ValidationError({"detail": "Não há reembolso pendente neste registo."})
        record.refresh_from_db()
        return Response(self.get_serializer(record).data)
