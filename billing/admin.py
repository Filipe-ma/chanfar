from django.contrib import admin

from .models import Payment, WebhookEvent


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    list_display = ("company", "method", "amount", "currency", "status", "created_at", "paid_at")
    list_filter = ("status", "method")
    search_fields = ("company__name", "payment_id", "reference")
    exclude = ("raw_response",)  # pode conter dados do provedor


@admin.register(WebhookEvent)
class WebhookEventAdmin(ReadOnlyAdmin):
    list_display = ("received_at", "event", "payment_id", "signature_valid", "processed", "result")
    list_filter = ("signature_valid", "processed", "event", "result")
    search_fields = ("payment_id", "dedupe_key")
    exclude = ("signature", "payload")
