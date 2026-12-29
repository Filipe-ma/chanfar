from rest_framework.test import APITestCase

from accounts.models import Company, Role, User


class SalesBase(APITestCase):
    def setUp(self):
        self.company = Company.objects.create(name="A")
        self.admin = User.objects.create_superuser(username="root", email="r@x.mz", password="pw-123456!")
        self.admin.company, self.admin.status = self.company, "active"
        self.admin.save()
        self.client.force_authenticate(self.admin)

    def login_employee(self, screens):
        role = Role.objects.create(company=self.company, name="R" + "".join(screens), allowed_screens=screens)
        user = User.objects.create_user(username="c", email="c@x.mz", password="pw-123456!")
        user.company, user.role, user.status = self.company, role, "active"
        user.save()
        self.client.force_authenticate(user)


class OnlineOrderTests(SalesBase):
    URL = "/api/sales/online-orders/"

    def test_create_filter_and_resolve(self):
        res = self.client.post(self.URL, {"customer_name": "Ana", "description": "Mesa 7 pés",
                                          "social_network": "facebook"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.client.get(self.URL + "?status=pending").data["count"], 1)
        self.client.patch(f"{self.URL}{res.data['id']}/", {"resolved": True, "is_paid": True}, format="json")
        self.assertEqual(self.client.get(self.URL + "?status=pending").data["count"], 0)

    def test_permission(self):
        self.login_employee(["pos"])
        self.assertEqual(self.client.get(self.URL).status_code, 403)


class ResellerSaleTests(SalesBase):
    def test_reseller_price_is_applied_by_server(self):
        from inventory.models import Category, Product, TaxCategory
        product = Product.objects.create(
            company=self.company, barcode="1", name="Taco", sales_price=100, qty=10,
            category=Category.objects.create(company=self.company, name="C"),
            tax_category=TaxCategory.objects.create(company=self.company, name="Isento"))
        res = self.client.patch(f"/api/inventory/products/{product.id}/reseller-price/",
                                {"reseller_price": "80"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        body = {"items": [{"product_id": product.id, "qty": 2}]}
        url = "/api/sales/sales/"
        self.assertEqual(self.client.post(url, body, format="json").data["total"], "200.00")
        res = self.client.post(url, {**body, "reseller": True}, format="json")
        self.assertEqual(res.data["total"], "160.00")
        self.assertTrue(res.data["is_reseller"])


class QuotationTests(SalesBase):
    URL = "/api/sales/quotations/"

    def test_create_update_total_and_permission(self):
        item = {"description": "Mesa", "qty": 2, "unit_price": "100.00"}
        res = self.client.post(self.URL, {"customer_name": "Ana", "items": []}, format="json")
        self.assertEqual(res.status_code, 400)
        res = self.client.post(self.URL, {"customer_name": "Ana", "items": [item]}, format="json")
        self.assertEqual(res.data["total"], "200.00")
        res = self.client.patch(f"{self.URL}{res.data['id']}/", {"items": [{**item, "qty": 3}]}, format="json")
        self.assertEqual(res.data["total"], "300.00")
        self.login_employee(["pos"])
        self.assertEqual(self.client.get(self.URL).status_code, 403)


class ResilienceAndPermissionTests(SalesBase):
    def test_resent_requests_do_not_duplicate(self):
        from inventory.models import Category, Product, TaxCategory
        product = Product.objects.create(
            company=self.company, barcode="1", name="Taco", sales_price=100, qty=10,
            category=Category.objects.create(company=self.company, name="C"),
            tax_category=TaxCategory.objects.create(company=self.company, name="Isento"))
        body = {"client_uuid": "abc", "items": [{"product_id": product.id, "qty": 2}]}
        first = self.client.post("/api/sales/sales/", body, format="json")
        again = self.client.post("/api/sales/sales/", body, format="json")
        self.assertEqual((first.status_code, again.status_code), (201, 200))
        self.assertEqual(first.data["id"], again.data["id"])
        product.refresh_from_db()
        self.assertEqual(product.qty, 8)

        url = "/api/sales/online-orders/"
        order = {"customer_name": "Ana", "description": "Mesa"}
        for _ in range(2):
            self.client.post(url, order, format="json", headers={"Idempotency-Key": "k1"})
        self.assertEqual(self.client.get(url).data["count"], 1)

    def test_new_modules_require_their_screen(self):
        self.login_employee(["pos"])
        for url in ("/api/maintenance/records/", "/api/sales/online-orders/", "/api/sales/quotations/",
                    "/api/inventory/warehouses/", "/api/inventory/units/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
