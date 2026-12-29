import json
from unittest.mock import patch

from django.test import override_settings
from rest_framework.test import APIClient, APITestCase

from accounts.models import Company, User
from inventory.models import Category, Product, TaxCategory
from sales.models import Sale

from .models import Payment
from .webhooks.signature import compute_signature

SECRET = "segredo-de-teste"
CFG = {"BASE_URL": "https://exemplo.test", "API_KEY": "k", "MERCHANT_ID": "m", "WALLET_CODE": "W",
       "WALLET_CODES": {}, "WEBHOOK_SECRET": SECRET, "TIMEOUT": 5,
       "SIGNATURE_META_KEY": "HTTP_X_WEBHOOK_SIGNATURE", "TIMESTAMP_META_KEY": "",
       "WEBHOOK_TOLERANCE_SECONDS": 300}


class FakeClient:
    def post(self, *args, **kwargs):
        return {"payment_id": "pay_1", "status": "pending"}


@override_settings(DEBITOPAY=CFG)
class SalePaymentTests(APITestCase):
    def setUp(self):
        company = Company.objects.create(name="A")
        owner = User.objects.create_user(username="dono", password="Segura-2026-xyz")
        owner.company, owner.status, owner.is_company_owner = company, "active", True
        owner.save()
        self.client.force_authenticate(owner)
        self.product = Product.objects.create(
            company=company, barcode="1", name="Taco", sales_price=100, qty=5,
            category=Category.objects.create(company=company, name="C"),
            tax_category=TaxCategory.objects.create(company=company, name="Isento"))
        patcher = patch("billing.services.sale_payment.DebitoPayClient", FakeClient)
        patcher.start()
        self.addCleanup(patcher.stop)

    def pay(self):
        res = self.client.post("/api/payments/sale/create/", {
            "items": [{"product_id": self.product.id, "qty": 2}], "payment_method": "emola",
            "phone": "861234567"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)

    def webhook(self, event, secret=SECRET):
        raw = json.dumps({"event": event, "payment_id": "pay_1", "merchant_id": "m"}).encode()
        return APIClient().generic("POST", "/api/webhooks/debitopay/", raw, content_type="application/json",
                                   HTTP_X_WEBHOOK_SIGNATURE=compute_signature(secret, raw))

    def state(self):
        self.product.refresh_from_db()
        return Sale.objects.get().payment_status, self.product.qty

    def test_success_and_bad_signature(self):
        self.pay()
        self.assertEqual(self.webhook("payment.completed", "errado").status_code, 401)
        self.assertEqual(self.state(), ("pending", 3))
        self.assertEqual(self.webhook("payment.completed").status_code, 200)
        self.assertEqual(self.state(), ("paid", 3))
        self.assertEqual(Payment.objects.get().status, "success")

    def test_failure_returns_stock(self):
        self.pay()
        self.webhook("payment.failed")
        self.assertEqual(self.state(), ("failed", 5))
