from rest_framework.test import APITestCase

from accounts.models import Company, User


class WarehouseTests(APITestCase):
    def setUp(self):
        self.company = Company.objects.create(name="A")
        self.admin = User.objects.create_superuser(username="root", email="r@x.mz", password="pw-123456!")
        self.admin.company, self.admin.status = self.company, "active"
        self.admin.save()
        self.client.force_authenticate(self.admin)

    def test_units_location_and_isolation(self):
        wid = self.client.post("/api/inventory/warehouses/", {"name": "Central"}, format="json").data["id"]
        url = "/api/inventory/units/"
        self.assertEqual(self.client.post(url, {"code": "M1", "name": "Mesa"}, format="json").status_code, 400)
        res = self.client.post(url, {"code": "M1", "name": "Mesa", "warehouse": wid}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["warehouse_name"], "Central")
        self.assertEqual(self.client.delete(f"/api/inventory/warehouses/{wid}/").status_code, 400)
        self.admin.company = Company.objects.create(name="B")
        self.admin.save()
        res = self.client.post(url, {"code": "M2", "name": "Mesa", "warehouse": wid}, format="json")
        self.assertEqual(res.status_code, 400)
