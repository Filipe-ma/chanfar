from django.contrib import admin

from .models import SmsMessage


@admin.register(SmsMessage)
class SmsMessageAdmin(admin.ModelAdmin):
    list_display = ("to_phone", "event", "status", "company", "created_at", "sent_at")
    list_filter = ("status", "event")
    readonly_fields = [f.name for f in SmsMessage._meta.fields]
