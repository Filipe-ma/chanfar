"""
Testes do RAZÃO (quem ganha quanto), do preço por método, das vendas pagas por
Debito Pay, de reembolsos, payouts e reconciliação.
Rodar:  python manage.py test billing
"""
import json
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import AccountStatus, Plan, PlanMethodPrice, User
from accounts.tests import client_for, make_company, make_employee
from billing.models import LedgerEntry, LedgerKind, Payment, PaymentKind, PaymentStatus, Payout
from billing.services import ledger
from billing.services.confirmation import reconcile_payment
from billing.services.debitopay_client import DebitoPayError
from billing.webhooks.signature import compute_signature
from inventory.models import Department, Product, TaxCategory
from sales.models import Sale

SECRET = "segredo-de-teste"
CFG = {
    "BASE_URL": "https://exemplo.test", "API_KEY": "sk_test_x", "MERCHANT_ID": "m-1",
    "WALLET_CODE": "W1", "WALLET_CODES": {}, "WEBHOOK_SECRET": SECRET, "TIMEOUT": 5,
    "SIGNATURE_META_KEY": "HTTP_X_WEBHOOK_SIGNATURE", "TIMESTAMP_META_KEY": "",
    "WEBHOOK_TOLERANCE_SECONDS": 300,
}
ORIGINS = ["http://localhost:3000"]


class FakeClient:
    """Cliente Debito Pay falso. `response` controla o que o 'provedor' devolve."""

    response = {"payment_id": "pay_1", "status": "pending"}
    status_response = {"status": "pending"}
    payout_response = {"success": True, "providerReference": "PR1"}
    fail = False
    last_payload = None

    def post(self, path, payload, idempotency_key=None, customer_ctx=None):
        FakeClient.last_payload = payload
        if FakeClient.fail:
            raise DebitoPayError("falhou", status_code=500)
        return dict(FakeClient.response)

    def check_status(self, payment_id):
        return dict(FakeClient.status_response)

    def payout_mpesa(self, payload):
        if FakeClient.fail:
            raise DebitoPayError("falhou", status_code=500)
        return dict(FakeClient.payout_response)

    def get(self, path, params=None):
        return {"success": True, "wallets": [{"currency": "MZN", "balance": 1000, "payment_method": "mpesa"}]}


def reset_fake():
    FakeClient.response = {"payment_id": "pay_1", "status": "pending"}
    FakeClient.status_response = {"status": "pending"}
    FakeClient.payout_response = {"success": True, "providerReference": "PR1"}
    FakeClient.fail = False
    FakeClient.last_payload = None


def webhook(payload):
    raw = json.dumps(payload).encode()
    return APIClient().generic("POST", "/api/webhooks/debitopay/", raw, content_type="application/json",
                               HTTP_X_WEBHOOK_SIGNATURE=compute_signature(SECRET, raw))


# =====================================================================
# Preço por método (M-Pesa / e-Mola ...) e regras da documentação
# =====================================================================
@override_settings(DEBITOPAY=CFG, PAYMENT_RETURN_ALLOWED_ORIGINS=ORIGINS)
class PlanMethodPriceTests(TestCase):
    URL = "/api/payments/plan/create/"

    def setUp(self):
        reset_fake()
        self.company, self.owner = make_company(status=AccountStatus.PENDING_PAYMENT, plan_slug=None)
        self.api = client_for(self.owner)
        p = patch("billing.services.plan_payment.DebitoPayClient", FakeClient)
        p.start()
        self.addCleanup(p.stop)
        self.plan = Plan.objects.get(slug="business")  # base 3500 MZN

    def pay(self, method, **extra):
        body = {"plan": "business", "payment_method": method, "phone": "841234567", **extra}
        return self.api.post(self.URL, body, format="json")

    def test_cada_metodo_pode_ter_o_seu_preco(self):
        PlanMethodPrice.objects.create(plan=self.plan, method="emola", price="3600.00")
        self.pay("mpesa")
        self.assertEqual(FakeClient.last_payload["amount"], 3500.0)   # preço base
        Payment.objects.all().delete()
        self.pay("emola")
        self.assertEqual(FakeClient.last_payload["amount"], 3600.0)   # preço específico do e-Mola
        self.assertEqual(Payment.objects.get().amount, Decimal("3600.00"))

    def test_api_publica_mostra_preco_por_metodo(self):
        PlanMethodPrice.objects.create(plan=self.plan, method="emola", price="3600.00")
        data = APIClient().get("/api/accounts/plans/").json()
        business = next(p for p in data if p["slug"] == "business")
        by_method = {m["method"]: m["price"] for m in business["available_methods"]}
        self.assertEqual(by_method["mpesa"], "3500.00")
        self.assertEqual(by_method["emola"], "3600.00")
        self.assertNotIn("payfast", by_method)  # sem preço em ZAR, PayFast não aparece

    def test_payfast_so_com_preco_em_zar(self):
        self.assertEqual(self.pay("payfast", return_url="http://localhost:3000/plans").status_code, 400)
        PlanMethodPrice.objects.create(plan=self.plan, method="payfast", price="350.00", currency="ZAR")
        resp = self.pay("payfast", return_url="http://localhost:3000/plans")
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(FakeClient.last_payload["currency"], "ZAR")

    def test_preco_por_metodo_rejeita_moeda_errada(self):
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            PlanMethodPrice(plan=self.plan, method="payfast", price=10, currency="MZN").full_clean()

    def test_minimo_do_emola_e_50(self):
        PlanMethodPrice.objects.create(plan=self.plan, method="emola", price="40.00")
        resp = self.pay("emola")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["code"], "amount_below_minimum")

    def test_metodo_sem_carteira_configurada_e_recusado(self):
        with override_settings(DEBITOPAY={**CFG, "WALLET_CODE": ""}):
            self.assertEqual(self.pay("mpesa").json()["code"], "method_unavailable")

    def test_carteira_por_metodo(self):
        with override_settings(DEBITOPAY={**CFG, "WALLET_CODES": {"mpesa": "99999"}}):
            self.pay("mpesa")
            self.assertEqual(FakeClient.last_payload["wallet_code"], "99999")


# =====================================================================
# Plano: M-Pesa síncrono, razão da plataforma e idempotência
# =====================================================================
@override_settings(DEBITOPAY=CFG, PAYMENT_RETURN_ALLOWED_ORIGINS=ORIGINS)
class PlanLedgerTests(TestCase):
    def setUp(self):
        reset_fake()
        self.company, self.owner = make_company(status=AccountStatus.PENDING_PAYMENT, plan_slug=None)
        self.api = client_for(self.owner)
        p = patch("billing.services.plan_payment.DebitoPayClient", FakeClient)
        p.start()
        self.addCleanup(p.stop)

    def test_mpesa_sincrono_ativa_a_conta_sem_esperar_o_webhook(self):
        FakeClient.response = {"payment_id": "pay_1", "status": "success", "transactionId": "DD55"}
        resp = self.api.post("/api/payments/plan/create/",
                             {"plan": "starter", "payment_method": "mpesa", "phone": "841234567"}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()["status"], "success")
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.ACTIVE)

    def test_pagamento_de_plano_e_100_por_cento_da_plataforma(self):
        FakeClient.response = {"payment_id": "pay_1", "status": "success"}
        self.api.post("/api/payments/plan/create/",
                      {"plan": "pro", "payment_method": "mpesa", "phone": "841234567"}, format="json")
        entry = LedgerEntry.objects.get()
        self.assertIsNone(entry.company_id)                      # plataforma
        self.assertEqual(entry.kind, LedgerKind.PLAN_REVENUE)
        self.assertEqual(entry.amount, Decimal("7500.00"))
        self.assertEqual(ledger.platform_total(), Decimal("7500.00"))

    def test_webhook_repetido_nao_duplica_o_razao(self):
        self.api.post("/api/payments/plan/create/",
                      {"plan": "starter", "payment_method": "emola", "phone": "861234567"}, format="json")
        body = {"event": "payment.completed", "data": {"payment_id": "pay_1", "amount": 1500, "currency": "MZN"}}
        self.assertEqual(webhook(body).status_code, 200)
        self.assertEqual(webhook({**body, "timestamp": "2026-01-01T00:00:00Z"}).status_code, 200)  # corpo diferente
        self.assertEqual(LedgerEntry.objects.count(), 1)

    def test_webhook_no_formato_da_documentacao(self):
        self.api.post("/api/payments/plan/create/",
                      {"plan": "starter", "payment_method": "mkesh", "phone": "821234567"}, format="json")
        resp = webhook({
            "event": "payment.completed",
            "data": {"payment_id": "pay_1", "merchant_id": "m-1", "wallet_code": "W1", "amount": 1500,
                     "currency": "MZN", "method": "mkesh", "reference": "EH2026", "paid_at": "2026-04-18T12:02:15Z"},
            "timestamp": "2026-04-18T12:02:16Z",
        })
        self.assertEqual(resp.status_code, 200)
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.ACTIVE)

    def test_reembolso_estorna_o_razao(self):
        FakeClient.response = {"payment_id": "pay_1", "status": "success"}
        self.api.post("/api/payments/plan/create/",
                      {"plan": "starter", "payment_method": "mpesa", "phone": "841234567"}, format="json")
        webhook({"event": "payment.refunded", "data": {"payment_id": "pay_1"}})
        self.assertEqual(Payment.objects.get().status, PaymentStatus.REFUNDED)
        self.assertEqual(ledger.platform_total(), Decimal("0.00"))  # entrada + estorno = 0

    def test_chargeback_so_regista_para_revisao(self):
        FakeClient.response = {"payment_id": "pay_1", "status": "success"}
        self.api.post("/api/payments/plan/create/",
                      {"plan": "starter", "payment_method": "mpesa", "phone": "841234567"}, format="json")
        resp = webhook({"event": "payment.chargeback", "data": {"payment_id": "pay_1"}})
        self.assertEqual(resp.json()["result"], "chargeback_needs_review")
        self.assertEqual(Payment.objects.get().status, PaymentStatus.SUCCESS)


# =====================================================================
# Reconciliação (check-status) — webhook perdido
# =====================================================================
@override_settings(DEBITOPAY=CFG)
class ReconcileTests(TestCase):
    def setUp(self):
        reset_fake()
        self.company, _ = make_company(status=AccountStatus.PENDING_PAYMENT, plan_slug=None)
        self.plan = Plan.objects.get(slug="starter")
        self.payment = Payment.objects.create(
            company=self.company, plan=self.plan, payment_id="pay_9", idempotency_key="k9",
            method="emola", amount=self.plan.price, currency="MZN",
        )

    def test_check_status_success_ativa_a_conta(self):
        FakeClient.status_response = {"status": "success", "amount": 1500, "currency": "MZN"}
        self.assertEqual(reconcile_payment(self.payment, client=FakeClient()), "activated")
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.ACTIVE)

    def test_check_status_failed_marca_failed(self):
        FakeClient.status_response = {"status": "failed"}
        reconcile_payment(self.payment, client=FakeClient())
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, PaymentStatus.FAILED)

    def test_ainda_pendente_nao_muda_nada(self):
        self.assertEqual(reconcile_payment(self.payment, client=FakeClient()), "still_pending")
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.status, PaymentStatus.PENDING)

    def test_tarefa_agendada_reconcilia_pendentes_antigos(self):
        from datetime import timedelta
        from django.utils import timezone
        from billing.tasks import reconcile_pending_payments
        Payment.objects.filter(pk=self.payment.pk).update(created_at=timezone.now() - timedelta(minutes=5))
        FakeClient.status_response = {"status": "success"}
        with patch("billing.services.debitopay_client.DebitoPayClient", FakeClient):
            result = reconcile_pending_payments()
        self.assertEqual(result, {"activated": 1})


# =====================================================================
# Vendas dos clientes da empresa: dinheiro na conta única + razão por empresa
# =====================================================================
@override_settings(DEBITOPAY=CFG, PAYMENT_RETURN_ALLOWED_ORIGINS=ORIGINS)
class SalePaymentTests(TestCase):
    URL = "/api/payments/sale/create/"

    def setUp(self):
        reset_fake()
        self.company, self.owner = make_company(plan_slug="starter")
        # comissão de 5% sobre as vendas pagas por Debito Pay
        Plan.objects.filter(slug="starter").update(transaction_fee_percent=Decimal("5.00"))
        dept = Department.objects.create(company=self.company, name="Geral")
        tax = TaxCategory.objects.create(company=self.company, name="Isento", percentage=0)
        self.product = Product.objects.create(
            company=self.company, department=dept, tax_category=tax, barcode="111", name="Água",
            sales_price=Decimal("100.00"), qty=10,
        )
        self.api = client_for(self.owner)
        p = patch("billing.services.sale_payment.DebitoPayClient", FakeClient)
        p.start()
        self.addCleanup(p.stop)

    def charge(self, qty=2, method="mpesa", **extra):
        body = {"items": [{"product_id": self.product.id, "qty": qty}], "payment_method": method,
                "phone": "841234567", **extra}
        return self.api.post(self.URL, body, format="json")

    def test_cria_venda_pendente_e_reserva_o_stock(self):
        resp = self.charge(qty=3)
        self.assertEqual(resp.status_code, 201, resp.content)
        sale = Sale.objects.get()
        self.assertEqual(sale.payment_status, "pending")
        self.assertEqual(sale.total, Decimal("300.00"))   # total calculado NO SERVIDOR
        self.product.refresh_from_db()
        self.assertEqual(self.product.qty, 7)
        payment = Payment.objects.get()
        self.assertEqual(payment.kind, PaymentKind.SALE)
        self.assertEqual(payment.amount, Decimal("300.00"))
        self.assertEqual(LedgerEntry.objects.count(), 0)  # nada no razão até confirmar

    def test_confirmacao_divide_o_valor_empresa_e_plataforma(self):
        self.charge(qty=2)   # 200 MZN, comissão 5% = 10, empresa fica com 190
        webhook({"event": "payment.completed", "data": {"payment_id": "pay_1", "amount": 200, "currency": "MZN"}})
        payment = Payment.objects.get()
        self.assertEqual(payment.status, PaymentStatus.SUCCESS)
        self.assertEqual(payment.platform_fee, Decimal("10.00"))
        self.assertEqual(payment.company_net, Decimal("190.00"))
        self.assertEqual(ledger.company_balance(self.company), Decimal("190.00"))   # devido à empresa
        self.assertEqual(ledger.platform_total(), Decimal("10.00"))                 # pertence à plataforma
        self.assertEqual(Sale.objects.get().payment_status, "paid")

    def test_mpesa_sincrono_paga_a_venda_na_hora(self):
        FakeClient.response = {"payment_id": "pay_1", "status": "success"}
        self.charge(qty=1)
        self.assertEqual(Sale.objects.get().payment_status, "paid")
        self.assertEqual(ledger.company_balance(self.company), Decimal("95.00"))

    def test_webhook_repetido_nao_duplica_o_saldo_da_empresa(self):
        self.charge(qty=2)
        body = {"event": "payment.completed", "data": {"payment_id": "pay_1"}}
        webhook(body)
        webhook({**body, "timestamp": "x"})
        self.assertEqual(ledger.company_balance(self.company), Decimal("190.00"))

    def test_falha_devolve_o_stock_e_cancela_a_venda(self):
        self.charge(qty=4)
        webhook({"event": "payment.failed", "data": {"payment_id": "pay_1"}})
        self.product.refresh_from_db()
        self.assertEqual(self.product.qty, 10)
        self.assertEqual(Sale.objects.get().payment_status, "failed")
        self.assertEqual(LedgerEntry.objects.count(), 0)

    def test_falha_do_provedor_ao_criar_devolve_o_stock(self):
        FakeClient.fail = True
        self.assertEqual(self.charge(qty=4).status_code, 502)
        self.product.refresh_from_db()
        self.assertEqual(self.product.qty, 10)
        self.assertEqual(Sale.objects.get().payment_status, "failed")

    def test_estoque_insuficiente_nao_cria_venda_nem_pagamento(self):
        resp = self.charge(qty=999)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(Payment.objects.count(), 0)

    def test_valor_minimo_do_emola_desfaz_a_venda(self):
        # 1 un. = 100 MZN passa; baixamos o preço para 20 MZN (< 50 mínimo do e-Mola)
        Product.objects.filter(pk=self.product.pk).update(sales_price=Decimal("20.00"))
        resp = self.charge(qty=1, method="emola")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["code"], "amount_below_minimum")
        self.assertEqual(Sale.objects.count(), 0)          # venda desfeita
        self.product.refresh_from_db()
        self.assertEqual(self.product.qty, 10)             # stock intacto

    def test_payfast_nao_e_aceite_em_vendas(self):
        self.assertEqual(self.charge(method="payfast").status_code, 400)

    def test_funcionario_sem_cargo_pos_nao_pode_cobrar(self):
        emp = make_employee(self.company, ["transactions"])
        body = {"items": [{"product_id": self.product.id, "qty": 1}], "payment_method": "mpesa", "phone": "841234567"}
        self.assertEqual(client_for(emp).post(self.URL, body, format="json").status_code, 403)

    def test_caixa_com_cargo_pos_pode_cobrar(self):
        emp = make_employee(self.company, ["pos"])
        body = {"items": [{"product_id": self.product.id, "qty": 1}], "payment_method": "mpesa", "phone": "841234567"}
        self.assertEqual(client_for(emp).post(self.URL, body, format="json").status_code, 201)

    def test_estado_da_venda_devolve_o_recibo_quando_paga(self):
        pid = self.charge(qty=1).json()["id"]
        self.assertNotIn("sale_data", self.api.get(f"/api/payments/sale/status/?id={pid}").json())
        webhook({"event": "payment.completed", "data": {"payment_id": "pay_1"}})
        data = self.api.get(f"/api/payments/sale/status/?id={pid}").json()
        self.assertEqual(data["status"], "success")
        self.assertEqual(data["sale_data"]["payment_status"], "paid")

    def test_empresa_nao_ve_pagamento_de_outra(self):
        pid = self.charge(qty=1).json()["id"]
        _, other = make_company(name="Outra", plan_slug="starter")
        self.assertEqual(client_for(other).get(f"/api/payments/sale/status/?id={pid}").status_code, 404)

    def test_dashboard_so_conta_vendas_pagas(self):
        self.charge(qty=1)    # pendente: não conta
        data = self.api.get("/api/sales/dashboard/").json()
        self.assertEqual(data["kpis"]["total_sales"], 0)
        webhook({"event": "payment.completed", "data": {"payment_id": "pay_1"}})
        self.assertEqual(self.api.get("/api/sales/dashboard/").json()["kpis"]["total_sales"], 1)

    def test_reembolso_de_venda_estorna_empresa_e_plataforma(self):
        FakeClient.response = {"payment_id": "pay_1", "status": "success"}
        self.charge(qty=2)
        webhook({"event": "payment.refunded", "data": {"payment_id": "pay_1"}})
        self.assertEqual(ledger.company_balance(self.company), Decimal("0.00"))
        self.assertEqual(ledger.platform_total(), Decimal("0.00"))
        self.assertEqual(Sale.objects.get().payment_status, "refunded")


# =====================================================================
# Ganhos por empresa, finanças da plataforma e payouts
# =====================================================================
@override_settings(DEBITOPAY=CFG)
class EarningsAndPayoutTests(TestCase):
    def setUp(self):
        reset_fake()
        self.admin = User.objects.create_superuser(username="root", password="Senha-Forte-123", email="r@x.co")
        self.c1, self.o1 = make_company(name="Loja A", plan_slug="starter")
        self.c2, self.o2 = make_company(name="Loja B", plan_slug="starter")
        # 2 empresas com vendas já confirmadas (lançadas direto no razão)
        for company, net, fee in [(self.c1, "950.00", "50.00"), (self.c2, "190.00", "10.00")]:
            pay = Payment.objects.create(
                company=company, kind=PaymentKind.SALE, idempotency_key=f"k{company.pk}", method="mpesa",
                amount=Decimal(net) + Decimal(fee), currency="MZN", status=PaymentStatus.SUCCESS,
                platform_fee=Decimal(fee), company_net=Decimal(net),
                paid_at=__import__("django.utils.timezone", fromlist=["now"]).now(),
            )
            ledger.post(f"pay:{pay.id}:sale_net", LedgerKind.SALE_NET, Decimal(net), "MZN", company=company, payment=pay)
            ledger.post(f"pay:{pay.id}:sale_fee", LedgerKind.SALE_FEE, Decimal(fee), "MZN", company=None, payment=pay)

    def test_dono_ve_so_os_seus_ganhos(self):
        data = client_for(self.o1).get("/api/payments/earnings/").json()
        self.assertEqual(Decimal(data["gross_received"]), Decimal("1000.00"))
        self.assertEqual(Decimal(data["platform_fees"]), Decimal("50.00"))
        self.assertEqual(Decimal(data["net_received"]), Decimal("950.00"))
        self.assertEqual(Decimal(data["balance"]), Decimal("950.00"))
        self.assertEqual(data["by_method"][0]["method"], "mpesa")

    def test_funcionario_nao_ve_ganhos(self):
        emp = make_employee(self.c1, ["pos", "transactions"])
        self.assertEqual(client_for(emp).get("/api/payments/earnings/").status_code, 403)

    def test_dono_tem_o_menu_earnings_e_funcionario_nao(self):
        self.assertIn("earnings", client_for(self.o1).get("/api/accounts/auth/me/").json()["allowed_menus"])
        emp = make_employee(self.c1, ["pos"])
        self.assertNotIn("earnings", client_for(emp).get("/api/accounts/auth/me/").json()["allowed_menus"])

    def test_plataforma_ve_quanto_e_dela_e_quanto_deve_a_cada_empresa(self):
        with patch("billing.payment_views.DebitoPayClient", FakeClient):
            data = client_for(self.admin).get("/api/payments/platform-finance/").json()
        self.assertEqual(Decimal(data["platform"]["sale_fees"]), Decimal("60.00"))      # 50 + 10
        self.assertEqual(Decimal(data["platform"]["total"]), Decimal("60.00"))
        self.assertEqual(Decimal(data["owed_to_companies"]), Decimal("1140.00"))        # 950 + 190
        balances = {r["company_name"]: Decimal(r["balance"]) for r in data["companies"]}
        self.assertEqual(balances, {"Loja A": Decimal("950.00"), "Loja B": Decimal("190.00")})
        self.assertTrue(data["wallet"]["ok"])

    def test_dono_nao_acessa_financas_da_plataforma(self):
        self.assertEqual(client_for(self.o1).get("/api/payments/platform-finance/").status_code, 403)

    def test_payout_debita_o_saldo_da_empresa(self):
        with patch("billing.services.payout.DebitoPayClient", FakeClient):
            resp = client_for(self.admin).post("/api/payments/payouts/",
                                               {"company_id": self.c1.pk, "amount": "400.00", "phone": "258841234567"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(Payout.objects.get().status, Payout.Status.SUCCESS)
        self.assertEqual(ledger.company_balance(self.c1), Decimal("550.00"))

    def test_payout_maior_que_o_saldo_e_recusado(self):
        with patch("billing.services.payout.DebitoPayClient", FakeClient):
            resp = client_for(self.admin).post("/api/payments/payouts/",
                                               {"company_id": self.c2.pk, "amount": "500.00", "phone": "258841234567"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["code"], "insufficient_balance")
        self.assertEqual(Payout.objects.count(), 0)

    def test_payout_recusado_pelo_provedor_devolve_o_saldo(self):
        FakeClient.fail = True
        with patch("billing.services.payout.DebitoPayClient", FakeClient):
            resp = client_for(self.admin).post("/api/payments/payouts/",
                                               {"company_id": self.c1.pk, "amount": "400.00", "phone": "258841234567"}, format="json")
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(Payout.objects.get().status, Payout.Status.FAILED)
        self.assertEqual(ledger.company_balance(self.c1), Decimal("950.00"))   # saldo intacto

    def test_so_superadmin_faz_payout(self):
        resp = client_for(self.o1).post("/api/payments/payouts/",
                                        {"company_id": self.c1.pk, "amount": "10", "phone": "258841234567"}, format="json")
        self.assertEqual(resp.status_code, 403)
