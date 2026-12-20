"""
Receptor dos webhooks do Debito Pay.

Garantias:
  • assinatura HMAC validada sobre o corpo BRUTO antes de confiar em qualquer campo;
  • cada evento é gravado em WebhookEvent (auditoria);
  • IDEMPOTENTE: o mesmo evento repetido não reativa a conta nem reinicia o ciclo;
  • resposta rápida: só atualiza Payment/Company, nada pesado.

Devolve sempre (status_http, corpo_json) para a view apenas repassar.
"""
import hashlib
import json
import logging
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import Payment, WebhookEvent
from ..services import confirmation
from ..models import PaymentStatus
from .signature import verify_signature

logger = logging.getLogger("billing")

# Eventos da documentação Debito Pay
EVT_COMPLETED = "payment.completed"
EVT_FAILED = "payment.failed"      # a documentação inclui aqui o "expirado"
EVT_EXPIRED = "payment.expired"
EVT_REFUNDED = "payment.refunded"
EVT_CHARGEBACK = "payment.chargeback"


def _field(payload: dict, key: str):
    """Lê um campo no topo do payload ou dentro de payload['data']."""
    value = payload.get(key)
    if value in (None, "") and isinstance(payload.get("data"), dict):
        value = payload["data"].get(key)
    return value


def _find_payment(payload: dict):
    """Localiza o Payment: 1º pelo payment_id do provedor, 2º pelo nosso id
    (enviado como source_id), 3º pela referência."""
    provider_id = _field(payload, "payment_id")
    if provider_id:
        found = Payment.objects.select_for_update().filter(payment_id=str(provider_id)).first()
        if found:
            return found
    source_id = _field(payload, "source_id")
    if source_id:
        try:
            found = Payment.objects.select_for_update().filter(id=UUID(str(source_id))).first()
            if found:
                return found
        except ValueError:
            pass
    reference = _field(payload, "reference")
    if reference:
        # `reference` pode ser a NOSSA (PLAN-/SALE-...) ou a do provedor (ex.: DD55JOL0XYT)
        return (
            Payment.objects.select_for_update().filter(reference=str(reference)).first()
            or Payment.objects.select_for_update().filter(provider_reference=str(reference)).first()
        )
    return None


def _apply_event(event_name: str, payload: dict) -> str:
    """Aplica o evento ao Payment/Company/razão. Devolve um código de resultado.
    Toda a lógica de negócio está em services/confirmation.py (partilhada com o
    M-Pesa síncrono e a reconciliação)."""
    with transaction.atomic():
        payment = _find_payment(payload)
        if payment is None:
            return "payment_not_found"

        if event_name == EVT_COMPLETED:
            return confirmation.mark_success(
                payment,
                provider_id=_field(payload, "payment_id"),
                amount=_field(payload, "amount"),
                currency=_field(payload, "currency"),
            )
        if event_name == EVT_FAILED:
            return confirmation.mark_failed(payment, PaymentStatus.FAILED)
        if event_name == EVT_EXPIRED:
            return confirmation.mark_failed(payment, PaymentStatus.EXPIRED)
        if event_name == EVT_REFUNDED:
            return confirmation.mark_refunded(payment)
        if event_name == EVT_CHARGEBACK:
            # Chargeback exige decisão humana: só registamos (ver WebhookEvent no admin).
            logger.warning("Chargeback recebido para o pagamento %s", payment.id)
            return "chargeback_needs_review"
        return "ignored_event"


def handle_webhook(raw_body: bytes, signature: str, timestamp: str = ""):
    cfg = settings.DEBITOPAY

    if not cfg["WEBHOOK_SECRET"]:
        logger.error("DEBITOPAY_WEBHOOK_SECRET não configurado — webhook recusado.")
        return 503, {"detail": "webhook_not_configured"}

    # ---- 1) assinatura (antes de confiar em qualquer campo) --------------
    body_hash = hashlib.sha256(raw_body).hexdigest()
    if not verify_signature(cfg["WEBHOOK_SECRET"], raw_body, signature, timestamp, cfg["WEBHOOK_TOLERANCE_SECONDS"]):
        WebhookEvent.objects.get_or_create(
            dedupe_key=f"invalid-{body_hash}"[:64],
            defaults={"signature": (signature or "")[:200], "signature_valid": False,
                      "result": "invalid_signature", "payload": {}},
        )
        return 401, {"detail": "invalid_signature"}

    # ---- 2) payload ------------------------------------------------------
    try:
        payload = json.loads(raw_body.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("payload não é um objeto")
    except (ValueError, UnicodeDecodeError):
        WebhookEvent.objects.get_or_create(
            dedupe_key=body_hash,
            defaults={"signature": signature[:200], "signature_valid": True, "processed": True,
                      "result": "invalid_payload", "processed_at": timezone.now()},
        )
        return 400, {"detail": "invalid_payload"}

    event_name = str(payload.get("event") or payload.get("type") or "")
    # Chave de deduplicação: id do evento (se o provedor enviar) ou hash do corpo.
    dedupe_key = str(payload.get("event_id") or body_hash)[:64]

    event, created = WebhookEvent.objects.get_or_create(
        dedupe_key=dedupe_key,
        defaults={
            "event": event_name[:60],
            "payment_id": str(_field(payload, "payment_id") or "")[:64],
            "merchant_id": str(_field(payload, "merchant_id") or "")[:64],
            "payload": payload,
            "signature": signature[:200],
            "signature_valid": True,
        },
    )
    # ---- 3) idempotência -------------------------------------------------
    if not created and event.processed:
        return 200, {"status": "duplicate", "result": event.result}

    # ---- 4) processa -----------------------------------------------------
    try:
        result = _apply_event(event_name, payload)
    except Exception as exc:  # noqa: BLE001 - queremos registar QUALQUER falha
        logger.exception("Falha a processar webhook %s", event.id)
        event.error = str(exc)[:1000]
        event.save(update_fields=["error"])
        return 500, {"detail": "processing_error"}  # o provedor tentará de novo

    if result == "payment_not_found":
        # Pode ser uma corrida: o webhook chegou ANTES de gravarmos o payment_id da
        # resposta. NÃO marcamos como processado e devolvemos 404, para o Debito Pay
        # tentar de novo (backoff até 24h). A reconciliação (check-status) também cobre.
        event.result = result
        event.save(update_fields=["result"])
        return 404, {"detail": "payment_not_found"}

    event.processed = True
    event.result = result
    event.processed_at = timezone.now()
    event.save(update_fields=["processed", "result", "processed_at"])
    return 200, {"status": "ok", "result": result}
