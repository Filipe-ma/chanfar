from django.db import transaction
from rest_framework.response import Response

from .models import SyncReceipt


class IdempotentCreateMixin:
    """Com o cabeçalho Idempotency-Key, repetir um POST devolve o registo já criado."""

    def create(self, request, *args, **kwargs):
        key = request.headers.get("Idempotency-Key")
        if not key:
            return super().create(request, *args, **kwargs)
        with transaction.atomic():
            receipt, new = SyncReceipt.objects.get_or_create(
                company=request.user.company, key=f"{type(self).__name__}:{key}"[:120])
            if not new:
                obj = self.get_queryset().filter(pk=receipt.object_id).first()
                return Response(self.get_serializer(obj).data if obj else {}, status=200)
            response = super().create(request, *args, **kwargs)
            receipt.object_id = response.data["id"]
            receipt.save(update_fields=["object_id"])
        return response
