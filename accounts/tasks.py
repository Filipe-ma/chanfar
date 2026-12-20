"""
Tarefas agendadas (Celery Beat) do ciclo de vida da conta.

    D+duração do plano (30 dias por padrão) → payment_reminder
    +5 dias depois do lembrete, sem pagar   → suspended

A tarefa roda 1x por dia (ver CELERY_BEAT_SCHEDULE em config/settings.py)
e é SEGURA para rodar mais vezes: cada transição só acontece se a conta
ainda estiver no estado de origem (UPDATE condicional).
"""
import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from notifications.tasks import send_sms

from .models import AccountStatus, Company

logger = logging.getLogger("accounts")


@shared_task
def check_account_lifecycle(now=None):
    """Aplica as transições automáticas. `now` só existe para testes."""
    now = now or timezone.now()
    grace = timedelta(days=getattr(settings, "ACCOUNT_REMINDER_GRACE_DAYS", 5))
    reminded = suspended = 0

    # ---- 1) ATIVA há mais de `duration_days` e ainda sem lembrete -> lembrete
    candidates = Company.objects.filter(
        account_status=AccountStatus.ACTIVE,
        activated_at__isnull=False,
        reminder_sent_at__isnull=True,
    ).select_related("subscription_plan")
    for company in candidates:
        if now < company.activated_at + timedelta(days=company.cycle_days):
            continue
        # UPDATE condicional: se outro processo já mudou o estado, não faz nada.
        changed = Company.objects.filter(pk=company.pk, account_status=AccountStatus.ACTIVE).update(
            account_status=AccountStatus.PAYMENT_REMINDER, reminder_sent_at=now
        )
        if changed:
            reminded += 1
            send_sms(
                company.owner_phone,
                f"Lembrete POS Pro: o plano da empresa {company.name} venceu. "
                f"Pague nos próximos {grace.days} dias para não perder o acesso.",
                event="other", company=company,
            )

    # ---- 2) LEMBRETE enviado há mais de 5 dias e sem pagamento -> suspensa
    overdue = Company.objects.filter(
        account_status=AccountStatus.PAYMENT_REMINDER,
        reminder_sent_at__lte=now - grace,
    )
    for company in overdue:
        changed = Company.objects.filter(pk=company.pk, account_status=AccountStatus.PAYMENT_REMINDER).update(
            account_status=AccountStatus.SUSPENDED, suspended_at=now
        )
        if changed:
            suspended += 1
            send_sms(
                company.owner_phone,
                f"A conta da empresa {company.name} no POS Pro foi suspensa por falta de pagamento. "
                "Entre no sistema para solicitar a reativação.",
                event="other", company=company,
            )

    logger.info("check_account_lifecycle: %s lembretes, %s suspensões", reminded, suspended)
    return {"reminded": reminded, "suspended": suspended}
