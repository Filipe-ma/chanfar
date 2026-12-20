from django.contrib import admin

from .models import LedgerEntry, Payment, Payout, SmsPurchase, SmsWallet, WebhookEvent


@admin.register(SmsWallet)
class SmsWalletAdmin(admin.ModelAdmin):
    list_display = ("company", "balance", "updated_at")


@admin.register(SmsPurchase)
class SmsPurchaseAdmin(admin.ModelAdmin):
    list_display = ("company", "quantity", "total_amount", "provider", "status", "created_at")
    list_filter = ("status", "provider")
    actions = ["confirm_selected"]

    def confirm_selected(self, request, queryset):
        for purchase in queryset.filter(status="pending"):
            purchase.confirm(reviewed_by=request.user)
    confirm_selected.short_description = "Confirmar pagamentos selecionados e creditar SMS"


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    """Pagamentos de plano. Somente leitura: o estado só muda pelo webhook."""

    list_display = ("company", "plan", "method", "amount", "currency", "status", "created_at", "paid_at")
    list_filter = ("status", "method", "plan")
    search_fields = ("company__name", "payment_id", "reference")
    # raw_response fica escondido (pode conter dados do provedor).
    exclude = ("raw_response",)
    readonly_fields = [f.name for f in Payment._meta.fields if f.name != "raw_response"]

    def has_add_permission(self, request):
        return False


@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    """Auditoria dos webhooks recebidos."""

    list_display = ("received_at", "event", "payment_id", "signature_valid", "processed", "result")
    list_filter = ("signature_valid", "processed", "event", "result")
    search_fields = ("payment_id", "dedupe_key")
    readonly_fields = [f.name for f in WebhookEvent._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(LedgerEntry)
class LedgerEntryAdmin(admin.ModelAdmin):
    """Razão: quem ganha quanto. Somente leitura (nunca se edita um lançamento;
    correções fazem-se com um lançamento de ajuste)."""

    list_display = ("created_at", "company", "kind", "amount", "currency", "note")
    list_filter = ("kind", "currency", "company")
    search_fields = ("ref", "note", "company__name")
    readonly_fields = [f.name for f in LedgerEntry._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Payout)
class PayoutAdmin(admin.ModelAdmin):
    list_display = ("created_at", "company", "amount", "currency", "status", "reference")
    list_filter = ("status",)
    readonly_fields = [f.name for f in Payout._meta.fields if f.name != "raw_response"]
    exclude = ("raw_response",)

    def has_add_permission(self, request):
        return False
