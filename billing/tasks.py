"""Tarefas agendadas do módulo de pagamentos."""
import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from .models import Payment, PaymentStatus
from .services.confirmation import reconcile_payment

logger = logging.getLogger("billing")


@shared_task
def reconcile_pending_payments():
    """Confere no Debito Pay (check-status) os pagamentos ainda PENDENTES, para o
    caso de um webhook se perder. Corre a cada 10 min (CELERY_BEAT_SCHEDULE).

    Só olha para pagamentos com mais de 1 min (dá tempo ao webhook normal) e de
    menos de 48 h (depois disso o provedor já os teria expirado)."""
    now = timezone.now()
    pending = Payment.objects.filter(
        status=PaymentStatus.PENDING, payment_id__isnull=False,
        created_at__lte=now - timedelta(minutes=1), created_at__gte=now - timedelta(hours=48),
    )
    results = {}
    for payment in pending:
        outcome = reconcile_payment(payment)
        results[outcome] = results.get(outcome, 0) + 1
    logger.info("reconcile_pending_payments: %s", results)
    return results
