from rest_framework.test import APITestCase

from accounts.models import Company, Role, User


class SupplierApiTests(APITestCase):
    def setUp(self):
        self.company = Company.objects.create(name="A")
        self.admin = User.objects.create_superuser(username="root", email="root@x.mz", password="pw-123456!")
        self.admin.company = self.company
        self.admin.status = "active"
        self.admin.save()
        self.client.force_authenticate(self.admin)

    def _supplier(self, name="TechMoz"):
        return self.client.post("/api/suppliers/suppliers/", {"name": name}, format="json")

    def test_create_supplier_and_order(self):
        sid = self._supplier().data["id"]
        res = self.client.post("/api/suppliers/orders/",
                               {"supplier": sid, "items": [{"description": "Giz", "qty": 10}]}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["items"][0]["qty"], 10)
        self.assertEqual(self.client.delete(f"/api/suppliers/suppliers/{sid}/").status_code, 400)

    def test_duplicate_and_empty_order_rejected(self):
        sid = self._supplier().data["id"]
        self.assertEqual(self._supplier("techmoz").status_code, 400)
        res = self.client.post("/api/suppliers/orders/", {"supplier": sid, "items": []}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_other_company_cannot_see_or_order(self):
        sid = self._supplier().data["id"]
        self.admin.company = Company.objects.create(name="B")
        self.admin.save()
        self.assertEqual(self.client.get("/api/suppliers/suppliers/").data["count"], 0)
        res = self.client.post("/api/suppliers/orders/",
                               {"supplier": sid, "items": [{"description": "x", "qty": 1}]}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_employee_without_permission_is_denied(self):
        role = Role.objects.create(company=self.company, name="Caixa", allowed_screens=["pos"])
        user = User.objects.create_user(username="caixa", email="c@x.mz", password="pw-123456!")
        user.company, user.role, user.status = self.company, role, "active"
        user.save()
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get("/api/suppliers/suppliers/").status_code, 403)
