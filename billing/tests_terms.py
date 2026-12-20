"""Testes do pagamento por PERÍODO: 1-5 meses, 1 ano (12) e 4 anos (48)."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import AccountStatus, Plan, PlanMethodPrice, term_days
from accounts.tasks import check_account_lifecycle
from accounts.tests import client_for, make_company
from billing.models import Payment
from billing.tests_ledger import CFG, ORIGINS, FakeClient, reset_fake, webhook


@override_settings(DEBITOPAY=CFG, PAYMENT_RETURN_ALLOWED_ORIGINS=ORIGINS)
class PaymentTermTests(TestCase):
    URL = "/api/payments/plan/create/"

    def setUp(self):
        reset_fake()
        self.company, self.owner = make_company(status=AccountStatus.PENDING_PAYMENT, plan_slug=None)
        self.api = client_for(self.owner)
        p = patch("billing.services.plan_payment.DebitoPayClient", FakeClient)
        p.start()
        self.addCleanup(p.stop)

    def pay(self, months, plan="starter", method="mpesa"):
        return self.api.post(self.URL, {"plan": plan, "payment_method": method, "phone": "841234567",
                                        "months": months}, format="json")

    def test_dias_de_cada_periodo(self):
        plan = Plan.objects.get(slug="starter")
        self.assertEqual([term_days(plan, m) for m in (1, 2, 3, 4, 5)], [30, 60, 90, 120, 150])
        self.assertEqual(term_days(plan, 12), 365)      # 1 ano = 365 dias
        self.assertEqual(term_days(plan, 48), 1461)     # 4 anos (com bissexto)

    def test_total_e_preco_mensal_vezes_meses(self):
        for months in (1, 2, 3, 4, 5, 12, 48):
            Payment.objects.all().delete()
            self.assertEqual(self.pay(months).status_code, 201, months)
            payment = Payment.objects.get()
            self.assertEqual(payment.amount, Decimal("1500.00") * months)
            self.assertEqual(payment.months, months)
            self.assertEqual(FakeClient.last_payload["amount"], 1500.0 * months)

    def test_periodo_invalido_e_recusado(self):
        for bad in (0, 6, 7, 24, 13, -1):
            self.assertEqual(self.pay(bad).status_code, 400, bad)
        self.assertEqual(Payment.objects.count(), 0)

    def test_sem_periodo_assume_um_mes(self):
        resp = self.api.post(self.URL, {"plan": "starter", "payment_method": "mpesa", "phone": "841234567"}, format="json")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(Payment.objects.get().months, 1)

    def test_preco_por_metodo_tambem_multiplica(self):
        PlanMethodPrice.objects.create(plan=Plan.objects.get(slug="starter"), method="emola", price="1600.00")
        self.pay(3, method="emola")
        self.assertEqual(Payment.objects.get().amount, Decimal("4800.00"))

    def test_pedidos_com_periodos_diferentes_nao_se_reaproveitam(self):
        self.pay(1)
        self.pay(12)
        self.assertEqual(Payment.objects.count(), 2)

    def test_webhook_ativa_pelos_dias_pagos(self):
        self.pay(12)
        webhook({"event": "payment.completed", "data": {"payment_id": "pay_1", "amount": 18000, "currency": "MZN"}})
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.ACTIVE)
        self.assertEqual(self.company.paid_days, 365)
        self.assertAlmostEqual((self.company.next_due_at - self.company.activated_at).days, 365, delta=0)

    def test_valor_de_um_mes_nao_ativa_um_pagamento_de_um_ano(self):
        self.pay(12)
        webhook({"event": "payment.completed", "data": {"payment_id": "pay_1", "amount": 1500, "currency": "MZN"}})
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.PENDING_PAYMENT)

    def test_lembrete_so_depois_do_periodo_pago(self):
        self.pay(3)
        webhook({"event": "payment.completed", "data": {"payment_id": "pay_1"}})
        # 60 dias depois: um pagamento de 3 meses ainda está em dia
        self.company.refresh_from_db()
        self.company.activated_at = timezone.now() - timedelta(days=60)
        self.company.save()
        check_account_lifecycle()
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.ACTIVE)
        # 91 dias depois: venceu
        self.company.activated_at = timezone.now() - timedelta(days=91)
        self.company.save()
        check_account_lifecycle()
        self.company.refresh_from_db()
        self.assertEqual(self.company.account_status, AccountStatus.PAYMENT_REMINDER)


class RenewalExtensionTests(TestCase):
    def test_pagar_antes_de_vencer_soma_os_dias_que_restam(self):
        company, _ = make_company(plan_slug="starter", activated_days_ago=10)   # 20 dias por correr
        before_start = company.activated_at
        company.activate(plan=Plan.objects.get(slug="starter"), days=365)       # renova 1 ano
        company.refresh_from_db()
        self.assertEqual(company.activated_at, before_start)                    # início não mexe
        self.assertEqual(company.paid_days, 30 + 365)
        self.assertEqual((company.next_due_at - timezone.now()).days, 20 + 365 - 1)

    def test_conta_em_lembrete_recomeca_hoje(self):
        company, _ = make_company(status=AccountStatus.PAYMENT_REMINDER, plan_slug="starter", activated_days_ago=31)
        company.activate(plan=Plan.objects.get(slug="starter"), days=60)
        company.refresh_from_db()
        self.assertEqual(company.paid_days, 60)
        self.assertLess((timezone.now() - company.activated_at).total_seconds(), 5)

    def test_mudar_de_plano_recomeca_hoje(self):
        company, _ = make_company(plan_slug="starter", activated_days_ago=10)
        company.activate(plan=Plan.objects.get(slug="pro"), days=90)
        company.refresh_from_db()
        self.assertEqual(company.subscription_plan.slug, "pro")
        self.assertEqual(company.paid_days, 90)
        self.assertLess((timezone.now() - company.activated_at).total_seconds(), 5)
