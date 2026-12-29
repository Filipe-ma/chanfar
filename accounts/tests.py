from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APITestCase

from .models import Company, Role, User

PASSWORD = "Segura-2026-xyz"
SALES = "/api/sales/sales/"


class Base(APITestCase):
    def setUp(self):
        cache.clear()
        self.company = Company.objects.create(name="Chanfar")
        self.owner = self.user("dono", owner=True)

    def user(self, username, owner=False, screens=None):
        role = Role.objects.create(company=self.company, name=username, allowed_screens=screens or [])
        user = User.objects.create_user(username=username, password=PASSWORD)
        user.company, user.role, user.status, user.is_company_owner = self.company, role, "active", owner
        user.save()
        return user


class LicenseTests(Base):
    def status_of(self, **license_fields):
        Company.objects.filter(pk=self.company.pk).update(**license_fields)
        self.owner.refresh_from_db()
        self.client.force_authenticate(User.objects.get(pk=self.owner.pk))
        return self.client.get(SALES).status_code

    def test_blocks_only_on_non_payment(self):
        today = timezone.localdate()
        self.assertEqual(self.status_of(billing_cycle="lifetime"), 200)
        self.assertEqual(self.status_of(billing_cycle="monthly", paid_until=today), 200)
        self.assertEqual(self.status_of(billing_cycle="monthly", paid_until=today - timedelta(days=5)), 200)
        self.assertEqual(self.status_of(billing_cycle="annual", paid_until=today - timedelta(days=6)), 403)
        self.assertEqual(self.client.get("/api/accounts/auth/me/").data["allowed_menus"], [])

    def test_register_payment_and_read_only_for_owner(self):
        today = timezone.localdate()
        self.company.billing_cycle, self.company.paid_until = "annual", today
        self.company.register_payment()
        self.assertGreater(self.company.paid_until, today + timedelta(days=360))
        self.client.force_authenticate(self.owner)
        self.client.patch("/api/accounts/company/me/", {"billing_cycle": "lifetime"}, format="json")
        self.company.refresh_from_db()
        self.assertEqual(self.company.billing_cycle, "annual")


class AccessTests(Base):
    def test_no_public_registration(self):
        for url in ("/api/accounts/auth/register/", "/api/accounts/company/create/", "/api/accounts/company/join/"):
            self.assertEqual(self.client.post(url, {}).status_code, 404, url)

    def test_owner_creates_employee_who_can_log_in(self):
        self.client.force_authenticate(self.owner)
        role = Role.objects.create(company=self.company, name="Caixa", allowed_screens=["pos"])
        body = {"username": "caixa", "password": PASSWORD, "role": role.id}
        res = self.client.post("/api/accounts/employees/", body, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertNotIn("password", res.data)
        self.assertEqual(self.client.post("/api/accounts/employees/", body, format="json").status_code, 400)
        self.client.force_authenticate(None)
        login = self.client.post("/api/accounts/auth/login/", {"username": "caixa", "password": PASSWORD})
        self.assertEqual(login.status_code, 200)
        self.assertEqual(self.client.post("/api/accounts/auth/logout/", {"refresh": login.data["refresh"]}).status_code, 204)
        again = self.client.post("/api/accounts/auth/refresh/", {"refresh": login.data["refresh"]})
        self.assertEqual(again.status_code, 401)

    def test_employee_cannot_create_accounts_or_use_other_company_role(self):
        self.client.force_authenticate(self.user("caixa", screens=["pos"]))
        self.assertEqual(self.client.post("/api/accounts/employees/", {}).status_code, 403)
        other = Role.objects.create(company=Company.objects.create(name="B"), name="x")
        self.client.force_authenticate(self.owner)
        res = self.client.post("/api/accounts/employees/",
                               {"username": "novo", "password": PASSWORD, "role": other.id}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_login_is_rate_limited(self):
        codes = [self.client.post("/api/accounts/auth/login/", {"username": "dono", "password": "x"}).status_code
                 for _ in range(11)]
        self.assertEqual(codes[-1], 429)
