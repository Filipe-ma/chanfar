"""
Testes de PAGAMENTO DE PLANO e WEBHOOK do Debito Pay.

Nenhum teste fala com a internet: o DebitoPayClient é substituído por um
"falso" (FakeClient). Rodar:  python manage.py test billing
"""
import json
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import AccountStatus, Plan
from accounts.tests import client_for, make_company
from billing.models import Payment, PaymentStatus, WebhookEvent
from billing.services.debitopay_client import DebitoPayError
from billing.webhooks.signature import compute_signature

SECRET = "segredo-de-teste"
CFG = {
    "BASE_URL": "https://exemplo.test", "API_KEY": "sk_test_x", "MERCHANT_ID": "m-1",
    "WALLET_CODE": "W1", "WALLET_CODES": {}, "WEBHOOK_SECRET": SECRET, "TIMEOUT": 5,
    "SIGNATURE_META_KEY": "HTTP_X_DEBITOPAY_SIGNATURE", "TIMESTAMP_META_KEY": "HTTP_X_DEBITOPAY_TIMESTAMP",
    "WEBHOOK_TOLERANCE_SECONDS": 300,
}


class FakeClient:
    """Substitui o cliente HTTP real. Guarda o último payload enviado."""

    last_payload = None
    fail = False

    def post(self, path, payload, idempotency_key=None, customer_ctx=None):
        FakeClient.last_payload = payload
        if FakeClient.fail:
            raise DebitoPayError("falhou", status_code=500)
        return {"payment_id": "pay_123", "status": "pending", "checkout_url": "https://pay.test/c/1"}


@override_settings(DEBITOPAY=CFG, PAYMENT_RETURN_ALLOWED_ORIGINS=["http://localhost:3000"])
class CreatePlanPaymentTests(TestCase):
    URL = "/api/payments/plan/create/"

    def setUp(self):
        FakeClient.fail = False
        FakeClient.last_payload = None
        self.company, self.owner = make_company(status=AccountStatus.PENDING_PAYMENT, plan_slug=None)
        self.api = client_for(self.owner)
        patcher = patch("billing.services.plan_payment.DebitoPayClient", FakeClient)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cria_pagamento_pending_com_preco_do_banco(self):
        resp = self.api.post(self.URL, {"plan": "business", "payment_method": "mpesa", "phone": "+258841234567"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.content)
        payment = Payment.objects.get()
        self.assertEqual(payment.status, PaymentStatus.PENDING)
        self.assertEqual(payment.amount, Plan.objects.get(slug="business").price)
        self.assertEqual(FakeClient.last_payload["amount"], 3500.0)
        self.assertEqual(payment.payment_id, "pay_123")

    def test_preco_enviado_pelo_cliente_e_ignorado(self):
        self.api.post(self.URL, {"plan": "starter", "payment_method": "mpesa", "phone": "841234567", "amount": 1}, format="json")
        self.assertEqual(Payment.objects.get().amount, Decimal("1500.00"))
        self.assertEqual(FakeClient.last_payload["amount"], 1500.0)

    def test_plano_inativo_e_recusado(self):
        Plan.objects.filter(slug="starter").update(is_active=False)
        resp = self.api.post(self.URL, {"plan": "starter", "payment_method": "mpesa", "phone": "841234567"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Payment.objects.count(), 0)

    def test_conta_nao_aprovada_nao_pode_pagar(self):
        self.company.account_status = AccountStatus.PENDING_APPROVAL
        self.company.save()
        resp = self.api.post(self.URL, {"plan": "starter", "payment_method": "mpesa", "phone": "841234567"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["code"], "account_not_payable")

    def test_metodo_movel_exige_telefone(self):
        self.owner.phone = ""
        self.owner.save()
        resp = self.api.post(self.URL, {"plan": "starter", "payment_method": "emola"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["code"], "invalid_phone")

    def test_cartao_exige_return_url_de_origem_permitida(self):
        bad = self.api.post(self.URL, {"plan": "starter", "payment_method": "visa_mastercard",
                                       "return_url": "https://evil.test/x"}, format="json")
        self.assertEqual(bad.status_code, 400)
        ok = self.api.post(self.URL, {"plan": "starter", "payment_method": "visa_mastercard",
                                      "return_url": "http://localhost:3000/plans"}, format="json")
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(ok.json()["checkout_url"], "https://pay.test/c/1")

    def test_duplo_clique_reutiliza_o_pagamento_pendente(self):
        body = {"plan": "starter", "payment_method": "mpesa", "phone": "841234567"}
        self.api.post(self.URL, body, format="json")
        self.api.post(self.URL, body, format="json")
        self.assertEqual(Payment.objects.count(), 1)

    def test_falha_do_provedor_marca_failed_e_devolve_502(self):
        FakeClient.fail = True
        resp = self.api.post(self.URL, {"plan": "starter", "payment_method": "mpesa", "phone": "841234567"}, format="json")
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(Payment.objects.get().status, PaymentStatus.FAILED)

    def test_funcionario_nao_pode_iniciar_pagamento(self):
        from accounts.tests import make_employee
        emp = make_employee(self.company, ["pos"])
        resp = client_for(emp).post(self.URL, {"plan": "starter", "payment_method": "mpesa", "phone": "841234567"}, format="json")
        self.assertEqual(resp.status_code, 403)

    def test_status_so_mostra_pagamentos_da_propria_empresa(self):
        self.api.post(self.URL, {"plan": "starter", "payment_method": "mpesa", "phone": "841234567"}, format="json")
        mine = Payment.objects.get()
        _, other_owner = make_company(name="Outra", status=AccountStatus.PENDING_PAYMENT, plan_slug=None)
        self.assertEqual(client_for(other_owner).get(f"/api/payments/status/?id={mine.id}").status_code, 404)
        self.assertEqual(self.api.get(f"/api/payments/status/?id={mine.id}").status_code, 200)

    def test_status_com_id_invalido_devolve_404(self):
        self.assertEqual(self.api.get("/api/payments/status/?id=nao-e-uuid").status_code, 404)


@override_settings(DEBITOPAY=CFG)
class WebhookTests(TestCase):
    URL = "/api/webhooks/debitopay/"

    def setUp(self):
        self.company, self.owner = make_company(status=AccountStatus.PENDING_PAYMENT, plan_slug=None)
        self.plan = Plan.objects.get(slug="pro")
        self.payment = Payment.objects.create(
            company=self.company, plan=self.plan, payment_id="pay_123", idempotency_key="k1",
            method="mpesa", amount=self.plan.price, currency="MZN",
        )

    def send(self, payload, secret=SECRET, raw=None, signature=None):
        raw = raw if raw is not None else json.dumps(payload).encode()
        sig = signature if signature is not None else compute_signature(secret, raw)
        return APIClient().generic("POST", self.URL, raw, content_type="application/json",
                                   HTTP_X_DEBITOPAY_SIGNATURE=sig)

    def completed(self, **extra):
        return {"event": "payment.completed", "payment_id": "pay_123", **extra}

    # ---- caminho feliz -----------------------------------------------------
    def test_payment_completed_ativa_a_conta_automaticamente(self):
        resp = self.send(self.completed())
        self.assertEqual(resp.status_code, 200)
        self.payment.refresh_from_db()
        self.company.refresh_from_db()
        self.assertEqual(self.payment.status, PaymentStatus.SUCCESS)
        self.assertIsNotNone(self.payment.paid_at)
        self.assertEqual(self.company.account_status, AccountStatus.ACTIVE)
        self.assertEqual(self.company.subscription_plan, self.plan)
        self.assertIsNotNone(self.company.activated_at)

    def test_aceita_prefixo_sha256_na_assinatura(self):
        raw = json.dumps(self.completed()).encode()
        resp = self.send(None, raw=raw, signature="sha256=" + compute_signature(SECRET, raw))
        self.assertEqual(resp.status_code, 200)

    def test_encontra_pagamento_pelo_source_id_quando_falta_payment_id(self):
        self.payment.payment_id = None
        self.payment.save()
        resp = self.send({"event": "payment.completed", "source_id": str(self.payment.id)})
        self.assertEqual(resp.status_code, 200)
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.ACTIVE)

    # ---- payment.failed ----------------------------------------------------
    def test_payment_failed_marca_failed_e_nao_ativa(self):
        resp = self.send({"event": "payment.failed", "payment_id": "pay_123"})
        self.assertEqual(resp.status_code, 200)
        self.payment.refresh_from_db()
        self.company.refresh_from_db()
        self.assertEqual(self.payment.status, PaymentStatus.FAILED)
        self.assertEqual(self.company.account_status, AccountStatus.PENDING_PAYMENT)

    def test_failed_tardio_nao_rebaixa_pagamento_ja_confirmado(self):
        self.send(self.completed())
        self.send({"event": "payment.failed", "payment_id": "pay_123"})
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, PaymentStatus.SUCCESS)

    def test_payment_expired(self):
        self.send({"event": "payment.expired", "payment_id": "pay_123"})
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, PaymentStatus.EXPIRED)

    # ---- segurança ---------------------------------------------------------
    def test_assinatura_invalida_devolve_401_e_nao_ativa(self):
        resp = self.send(self.completed(), secret="outro-segredo")
        self.assertEqual(resp.status_code, 401)
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.PENDING_PAYMENT)

    def test_sem_assinatura_devolve_401(self):
        self.assertEqual(self.send(self.completed(), signature="").status_code, 401)

    def test_payload_adulterado_depois_de_assinado_e_recusado(self):
        raw = json.dumps(self.completed()).encode()
        sig = compute_signature(SECRET, raw)
        tampered = raw.replace(b"pay_123", b"pay_999")
        self.assertEqual(self.send(None, raw=tampered, signature=sig).status_code, 401)

    @override_settings(DEBITOPAY={**CFG, "WEBHOOK_SECRET": ""})
    def test_sem_segredo_configurado_recusa_tudo(self):
        self.assertEqual(self.send(self.completed(), secret="").status_code, 503)

    def test_payload_invalido_devolve_400(self):
        self.assertEqual(self.send(None, raw=b"isto nao e json").status_code, 400)

    def test_valor_diferente_do_cobrado_nao_ativa(self):
        resp = self.send(self.completed(amount=1, currency="MZN"))
        self.assertEqual(resp.status_code, 200)
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.PENDING_PAYMENT)
        self.assertEqual(WebhookEvent.objects.get(event="payment.completed").result, "amount_mismatch")

    def test_valor_correto_no_webhook_ativa(self):
        self.send(self.completed(amount=str(self.plan.price), currency="MZN"))
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.ACTIVE)

    # ---- casos de borda ----------------------------------------------------
    def test_payment_inexistente_devolve_404_para_o_provedor_tentar_de_novo(self):
        resp = self.send({"event": "payment.completed", "payment_id": "nao_existe"})
        self.assertEqual(resp.status_code, 404)
        event = WebhookEvent.objects.get()
        self.assertEqual(event.result, "payment_not_found")
        self.assertFalse(event.processed)  # fica pendente: uma nova entrega será processada

    def test_conta_nunca_aprovada_nao_e_ativada(self):
        self.company.account_status = AccountStatus.PENDING_APPROVAL
        self.company.save()
        self.send(self.completed())
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.PENDING_APPROVAL)

    # ---- idempotência ------------------------------------------------------
    def test_evento_duplicado_nao_reinicia_o_ciclo(self):
        self.send(self.completed(event_id="evt_1"))
        self.company.refresh_from_db()
        first_activation = self.company.activated_at

        resp = self.send(self.completed(event_id="evt_1"))
        self.assertEqual(resp.json()["status"], "duplicate")
        self.company.refresh_from_db()
        self.assertEqual(self.company.activated_at, first_activation)
        self.assertEqual(WebhookEvent.objects.count(), 1)

    def test_mesmo_pagamento_com_event_id_novo_nao_reinicia_o_ciclo(self):
        self.send(self.completed(event_id="evt_1"))
        self.company.refresh_from_db()
        first_activation = self.company.activated_at
        resp = self.send(self.completed(event_id="evt_2"))
        self.assertEqual(resp.json()["result"], "already_success")
        self.company.refresh_from_db()
        self.assertEqual(self.company.activated_at, first_activation)

    # ---- fluxo completo do briefing -----------------------------------------
    def test_suspensa_paga_e_volta_a_ativa_com_ciclo_novo(self):
        self.company.account_status = AccountStatus.SUSPENDED
        self.company.save()
        self.send(self.completed())
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.ACTIVE)
        self.assertIsNone(self.company.suspended_at)
        self.assertIsNone(self.company.reminder_sent_at)

    def test_pending_reactivation_paga_e_volta_a_ativa(self):
        self.company.account_status = AccountStatus.PENDING_REACTIVATION
        self.company.save()
        self.send(self.completed())
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.ACTIVE)
