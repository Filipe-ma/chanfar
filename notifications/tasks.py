import logging

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .providers import SmsSendError, get_sms_provider

logger = logging.getLogger("notifications")

@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def send_sms_task(self, to_phone: str, body: str, event: str = "other", company_id: int | None = None):
    """Envia um SMS de forma assíncrona e regista o resultado."""
    from .models import SmsMessage

    company = None
    if company_id:
        from accounts.models import Company
        company = Company.objects.filter(pk=company_id).first()

    if not settings.SMS_GATEWAY_API_KEY:
        return {"success": False}  # SMS por configurar: não há nada a enviar

    message = SmsMessage.objects.create(
        company=company, to_phone=to_phone, body=body, event=event, status="queued"
    )

    provider = get_sms_provider()
    try:
        result = provider.send(to_phone, body)
        message.status = "sent"
        message.provider = provider.name
        message.provider_response = str(result.get("raw", ""))
        message.sent_at = timezone.now()
        message.save(update_fields=["status", "provider", "provider_response", "sent_at"])
        return {"success": True}
    except SmsSendError as exc:
        message.status = "failed"
        message.provider_response = str(exc)
        message.save(update_fields=["status", "provider_response"])
        raise self.retry(exc=exc)


def send_sms(to_phone: str, body: str, event: str = "other", company=None):
    """Ponto de entrada usado pelo resto do projeto (views/signals) para
    disparar um SMS. Sempre assíncrono via Celery (.delay); em
    desenvolvimento sem worker rodando, ative CELERY_TASK_ALWAYS_EAGER=1
    no .env para executar na hora, de forma síncrona."""
    if not to_phone:
        return
    company_id = company.id if company is not None else None
    send_sms_task.delay(to_phone, body, event, company_id)
