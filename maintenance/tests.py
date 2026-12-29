from rest_framework.test import APITestCase

from accounts.models import Company, Role, User

URL = "/api/maintenance/records/"


class MaintenanceApiTests(APITestCase):
    def setUp(self):
        self.company = Company.objects.create(name="A")
        self.admin = User.objects.create_superuser(username="root", email="r@x.mz", password="pw-123456!")
        self.admin.company, self.admin.status = self.company, "active"
        self.admin.save()
        self.client.force_authenticate(self.admin)

    def _create(self, **extra):
        return self.client.post(URL, {"item": "Mesa 1", "problem": "Pano rasgado", **extra}, format="json")

    def test_refund_rules(self):
        self.assertEqual(self._create(refund_required=True, refund_amount="100").status_code, 400)
        self.assertEqual(self._create(severity="serious", refund_required=True).status_code, 400)
        res = self._create(severity="serious", refund_required=True, refund_amount="500")
        self.assertEqual(res.status_code, 201, res.data)
        url = f"{URL}{res.data['id']}/"
        self.assertIsNotNone(self.client.post(url + "refund/").data["refunded_at"])
        self.assertEqual(self.client.post(url + "refund/").status_code, 400)
        self.assertEqual(self.client.patch(url, {"refund_amount": "1"}, format="json").status_code, 400)
        self.assertEqual(self.client.delete(url).status_code, 400)

    def test_resolved_needs_solution(self):
        self.assertEqual(self._create(resolved=True).status_code, 400)
        self.assertEqual(self._create(resolved=True, solution="Pano novo").status_code, 201)

    def test_permission_and_isolation(self):
        pk = self._create().data["id"]
        role = Role.objects.create(company=self.company, name="Caixa", allowed_screens=["pos"])
        user = User.objects.create_user(username="c", email="c@x.mz", password="pw-123456!")
        user.company, user.role, user.status = self.company, role, "active"
        user.save()
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.admin.company = Company.objects.create(name="B")
        self.admin.save()
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.get(f"{URL}{pk}/").status_code, 404)
