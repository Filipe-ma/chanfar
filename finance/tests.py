from rest_framework.test import APITestCase

from accounts.models import Company, User
from inventory.models import Category, Product, TaxCategory
from sales.services import create_sale
from suppliers.models import Supplier

F = "/api/finance/"


class FinanceTests(APITestCase):
    def setUp(self):
        self.company = Company.objects.create(name="A")
        self.user = User.objects.create_superuser(username="r", email="r@x.mz", password="pw-123456!")
        self.user.company, self.user.status = self.company, "active"
        self.user.save()
        self.client.force_authenticate(self.user)
        self.product = Product.objects.create(
            company=self.company, barcode="1", name="Mesa", sales_price=100, qty=10,
            category=Category.objects.create(company=self.company, name="C"),
            tax_category=TaxCategory.objects.create(company=self.company, name="Isento"))

    def post(self, path, data=None):
        return self.client.post(F + path, data or {}, format="json")

    def stock(self):
        self.product.refresh_from_db()
        return self.product.qty

    def test_cash_and_return(self):
        self.assertEqual(self.post("cash/open/", {"amount": 50}).status_code, 201)
        self.assertEqual(self.post("cash/open/", {"amount": 1}).status_code, 400)
        sale = create_sale(self.user, [{"product_id": self.product.id, "qty": 2}])
        line = sale.items.get().id
        body = {"sale": sale.id, "reason": "defeito", "items": [{"sale_item": line, "qty": 1}]}
        rid = self.post("returns/", body).data["id"]
        self.assertEqual(self.post("returns/", {**body, "items": [{"sale_item": line, "qty": 2}]}).status_code, 400)
        self.assertEqual(self.post(f"returns/{rid}/refund/").status_code, 200)
        self.assertEqual(self.post(f"returns/{rid}/refund/").status_code, 400)
        self.assertEqual(self.stock(), 9)
        res = self.post("cash/close/", {"amount": 150})
        self.assertEqual(float(res.data["expected_balance"]), 150)

    def test_payable_cannot_be_overpaid(self):
        supplier = Supplier.objects.create(company=self.company, name="F")
        pid = self.post("payables/", {"supplier": supplier.id, "description": "x", "amount": 100,
                                      "due_date": "2027-01-10"}).data["id"]
        self.assertEqual(self.post(f"payables/{pid}/pay/", {"amount": 60}).status_code, 200)
        self.assertEqual(self.post(f"payables/{pid}/pay/", {"amount": 60}).status_code, 400)

    def test_count_applies_difference(self):
        count = self.post("counts/").data
        create_sale(self.user, [{"product_id": self.product.id, "qty": 1}])
        item = str(count["items"][0]["id"])
        self.assertEqual(self.post(f"counts/{count['id']}/save_items/", {"counted": {item: 8}}).status_code, 200)
        self.assertEqual(self.post(f"counts/{count['id']}/complete/").status_code, 200)
        self.assertEqual(self.stock(), 7)  # 9 após a venda, menos 2 em falta

    def test_report_and_isolation(self):
        create_sale(self.user, [{"product_id": self.product.id, "qty": 1}])
        self.assertEqual(float(self.client.get(F + "report/").data["sales_total"]), 100)
        self.assertEqual(self.client.get(F + "report/?from=abc").status_code, 400)
        self.user.company = Company.objects.create(name="B")
        self.user.save()
        self.assertEqual(self.client.get(F + "report/").data["sales_count"], 0)


class CustomerTests(APITestCase):
    def setUp(self):
        user = User.objects.create_superuser(username="r", email="r@x.mz", password="pw-123456!")
        user.company, user.status = Company.objects.create(name="A"), "active"
        user.save()
        self.client.force_authenticate(user)

    def test_customer_payment_flow(self):
        cid = self.client.post("/api/sales/customers/", {"name": "Ana"}, format="json").data["id"]
        res = self.client.post("/api/sales/pagamentos/", {
            "cliente": cid, "valor_total": "50", "data_vencimento": "2020-01-01"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.client.get("/api/sales/pagamentos/hoje/").data["count"], 1)
        url = f"/api/sales/pagamentos/{res.data['id']}/marcar-pago/"
        first = self.client.post(url).data["data_pagamento"]
        self.assertEqual(self.client.post(url).data["data_pagamento"], first)
        self.assertEqual(self.client.get("/api/sales/pagamentos/pagos/").data["count"], 1)
        self.assertIsNone(self.client.get(f"/api/sales/pagamentos/proximo/?cliente={cid}").data)
