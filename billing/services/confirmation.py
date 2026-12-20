"""
Confirmação / falha / reembolso de pagamentos — UM só caminho para o webhook,
para a resposta síncrona do M-Pesa e para a reconciliação (check-status).
Tudo é idempotente: repetir não duplica lançamentos nem reinicia o ciclo.

Resultado de plano:  receita 100% da plataforma + ativa a conta.
Resultado de venda:  parte da empresa (valor − comissão) + comissão da plataforma.
"""
import logging
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from accounts.models import AccountStatus, Company

from ..models import LedgerKind, Payment, PaymentKind, PaymentStatus
from . import ledger

logger = logging.getLogger("billing")
CENTS = Decimal("0.01")


def amount_matches(payment: Payment, amount, currency) -> bool:
    """Se o provedor informar valor/moeda, têm de bater com o que cobrámos."""
    if currency and str(currency).upper() != payment.currency.upper():
        return False
    if amount is not None:
        try:
            return Decimal(str(amount)).quantize(CENTS) == payment.amount
        except (InvalidOperation, ValueError):
            return False
    return True


def mark_success(payment: Payment, provider_id=None, amount=None, currency=None) -> str:
    """Deve ser chamada DENTRO de transaction.atomic, com `payment` já travado
    (select_for_update). Devolve um código de resultado."""
    if payment.status == PaymentStatus.SUCCESS:
        return "already_success"  # idempotência
    if payment.status == PaymentStatus.REFUNDED:
        return "ignored_after_refunded"
    if not amount_matches(payment, amount, currency):
        logger.error("Valor/moeda diferente do cobrado (payment=%s)", payment.id)
        return "amount_mismatch"  # NÃO confirma: possível fraude/erro

    payment.status = PaymentStatus.SUCCESS
    payment.paid_at = timezone.now()
    if provider_id and not payment.payment_id:
        payment.payment_id = str(provider_id)

    company = Company.objects.select_for_update().get(pk=payment.company_id)

    # ------------------------------------------------------------ PLANO
    if payment.kind == PaymentKind.PLAN:
        payment.save(update_fields=["status", "paid_at", "payment_id", "updated_at"])
        # 100% do valor é da plataforma
        ledger.post(f"pay:{payment.id}:plan_revenue", LedgerKind.PLAN_REVENUE, payment.amount,
                    payment.currency, company=None, payment=payment, note=f"Plano {payment.plan.name} — {company.name}")
        if company.account_status == AccountStatus.PENDING_APPROVAL:
            return "paid_but_not_approved"  # dinheiro registado, mas a conta nunca foi aprovada
        # ativa/renova/reativa. Os dias vêm do período PAGO (ex.: 3 meses = 90 dias).
        company.activate(plan=payment.plan, days=payment.period_days or None)
        return "activated"

    # ------------------------------------------------------------ VENDA
    fee_percent = company.subscription_plan.transaction_fee_percent if company.subscription_plan_id else Decimal("0")
    fee = (payment.amount * fee_percent / Decimal("100")).quantize(CENTS)
    net = payment.amount - fee
    payment.platform_fee = fee
    payment.company_net = net
    payment.save(update_fields=["status", "paid_at", "payment_id", "platform_fee", "company_net", "updated_at"])

    ledger.post(f"pay:{payment.id}:sale_net", LedgerKind.SALE_NET, net, payment.currency,
                company=company, payment=payment, note=f"Venda {payment.reference}")
    if fee > 0:
        ledger.post(f"pay:{payment.id}:sale_fee", LedgerKind.SALE_FEE, fee, payment.currency,
                    company=None, payment=payment, note=f"Comissão {fee_percent}% — {company.name}")

    result = "sale_paid"
    sale = payment.sale
    if sale is not None:
        from sales import services as sale_services

        was_failed = sale.payment_status == "failed"
        sale.payment_status = "paid"
        sale.save(update_fields=["payment_status"])
        if was_failed and not sale_services.redebit_stock(sale):
            # Pagou depois de a venda ter sido cancelada e já não há stock: precisa de atenção humana.
            result = "paid_stock_conflict"
            logger.error("Pagamento %s chegou após cancelamento e sem stock", payment.id)
        # SMS só depois do commit (se a transação falhar, não se envia)
        transaction.on_commit(lambda: sale_services.send_sale_confirmation_sms(sale))
    return result


def mark_failed(payment: Payment, new_status=PaymentStatus.FAILED) -> str:
    """Pagamento falhou/expirou. Só atua sobre pagamentos PENDENTES; nunca
    "rebaixa" um pagamento já confirmado. Em vendas devolve o stock."""
    if payment.status != PaymentStatus.PENDING:
        return f"ignored_after_{payment.status}"
    payment.status = new_status
    payment.save(update_fields=["status", "updated_at"])
    if payment.kind == PaymentKind.SALE and payment.sale_id:
        from sales import services as sale_services

        sale = payment.sale
        if sale.payment_status == "pending":
            sale.payment_status = "failed"
            sale.save(update_fields=["payment_status"])
            sale_services.restore_stock(sale)  # o stock volta a ficar disponível
    return new_status


def mark_refunded(payment: Payment) -> str:
    """Reembolso: estorna os lançamentos do razão. Não suspende a conta
    automaticamente (decisão humana)."""
    if payment.status != PaymentStatus.SUCCESS:
        return f"ignored_after_{payment.status}"
    payment.status = PaymentStatus.REFUNDED
    payment.save(update_fields=["status", "updated_at"])
    ledger.reverse_payment(payment)
    if payment.kind == PaymentKind.SALE and payment.sale_id:
        payment.sale.payment_status = "refunded"
        payment.sale.save(update_fields=["payment_status"])
    return "refunded"


# ---------------------------------------------------------------------
# Atalhos que abrem a transação e travam a linha (para quem não está num webhook)
# ---------------------------------------------------------------------
def confirm_by_pk(pk, provider_id=None, amount=None, currency=None) -> str:
    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=pk)
        return mark_success(payment, provider_id, amount, currency)


def fail_by_pk(pk, new_status=PaymentStatus.FAILED) -> str:
    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=pk)
        return mark_failed(payment, new_status)


def reconcile_payment(payment: Payment, client=None) -> str:
    """Pergunta ao Debito Pay (check-status) o estado de um pagamento pendente e
    aplica o resultado. Cobre o caso de um webhook se perder."""
    from .debitopay_client import DebitoPayClient, DebitoPayError

    if payment.status != PaymentStatus.PENDING or not payment.payment_id:
        return "skipped"
    client = client or DebitoPayClient()
    try:
        remote = client.check_status(payment.payment_id)
    except DebitoPayError:
        return "provider_error"

    status = remote.get("status")
    if status == "success":
        return confirm_by_pk(payment.pk, provider_id=payment.payment_id,
                             amount=remote.get("amount"), currency=remote.get("currency"))
    if status in ("failed", "expired"):
        return fail_by_pk(payment.pk, PaymentStatus.EXPIRED if status == "expired" else PaymentStatus.FAILED)
    Payment.objects.filter(pk=payment.pk).update(updated_at=timezone.now())  # ainda pendente
    return "still_pending"
