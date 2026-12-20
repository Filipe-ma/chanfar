"""
Testes de CONTA, PLANOS, PERMISSÕES e CICLO DE VIDA.

Como rodar:   python manage.py test accounts billing
(Os 3 planos Starter/Business/Pro já existem: são criados pela migração 0003.)
"""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AccountStatus, Company, Plan, Role, User
from accounts.permissions import get_allowed_menus
from accounts.tasks import check_account_lifecycle


def make_company(name="Loja Teste", status=AccountStatus.ACTIVE, plan_slug="starter", activated_days_ago=0):
    """Cria empresa + dono. Por padrão já ativa no plano Starter."""
    company = Company.objects.create(name=name, account_status=status)
    if plan_slug:
        company.subscription_plan = Plan.objects.get(slug=plan_slug)
    if status in (AccountStatus.ACTIVE, AccountStatus.PAYMENT_REMINDER):
        company.activated_at = timezone.now() - timedelta(days=activated_days_ago)
    company.save()
    owner = User.objects.create_user(
        username=f"dono_{company.pk}", password="Senha-Forte-123", company=company,
        is_company_owner=True, status="active", phone="+258841234567",
    )
    return company, owner


def make_employee(company, screens, username="func"):
    role = Role.objects.create(company=company, name=f"Cargo {username}", allowed_screens=screens)
    return User.objects.create_user(
        username=username, password="Senha-Forte-123", company=company, role=role, status="active"
    )


def client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


class PlanTests(TestCase):
    def test_planos_semeados_com_menus(self):
        starter = Plan.objects.get(slug="starter")
        pro = Plan.objects.get(slug="pro")
        self.assertIn("pos", starter.menus)
        self.assertNotIn("marketplace", starter.menus)
        self.assertIn("marketplace", pro.menus)

    def test_lista_publica_so_mostra_planos_ativos(self):
        Plan.objects.filter(slug="business").update(is_active=False)
        resp = APIClient().get("/api/accounts/plans/")
        self.assertEqual(resp.status_code, 200)
        slugs = [p["slug"] for p in resp.json()]
        self.assertEqual(slugs, ["starter", "pro"])

    def test_plano_nao_aceita_menu_desconhecido(self):
        from django.core.exceptions import ValidationError
        plan = Plan(slug="x", name="X", price=1, menus=["pos", "inexistente"])
        with self.assertRaises(ValidationError):
            plan.full_clean()


class AccountLifecycleTests(TestCase):
    def test_nova_empresa_comeca_pending_approval(self):
        company = Company.objects.create(name="Nova")
        self.assertEqual(company.account_status, AccountStatus.PENDING_APPROVAL)

    def test_criar_empresa_pela_api_ignora_plano_enviado_pelo_cliente(self):
        user = User.objects.create_user(username="cli", password="Senha-Forte-123", status="active")
        resp = client_for(user).post("/api/accounts/company/create/", {"name": "Minha Loja", "plan": "pro"})
        self.assertEqual(resp.status_code, 201)
        company = Company.objects.get(name="Minha Loja")
        self.assertEqual(company.account_status, AccountStatus.PENDING_APPROVAL)
        self.assertIsNone(company.subscription_plan)  # plano NÃO vem do cliente

    def test_superadmin_aprova_e_vai_para_pending_payment(self):
        company, _ = make_company(status=AccountStatus.PENDING_APPROVAL, plan_slug=None)
        admin = User.objects.create_superuser(username="root", password="Senha-Forte-123", email="r@x.co")
        resp = client_for(admin).post(f"/api/accounts/admin/companies/{company.pk}/approve/")
        self.assertEqual(resp.status_code, 200)
        company.refresh_from_db()
        self.assertEqual(company.account_status, AccountStatus.PENDING_PAYMENT)
        self.assertIsNotNone(company.approved_at)

    def test_dono_nao_pode_aprovar_a_propria_conta(self):
        company, owner = make_company(status=AccountStatus.PENDING_APPROVAL, plan_slug=None)
        resp = client_for(owner).post(f"/api/accounts/admin/companies/{company.pk}/approve/")
        self.assertEqual(resp.status_code, 403)
        company.refresh_from_db()
        self.assertEqual(company.account_status, AccountStatus.PENDING_APPROVAL)

    def test_activate_reinicia_o_ciclo(self):
        company, _ = make_company(status=AccountStatus.SUSPENDED)
        company.reminder_sent_at = timezone.now()
        company.suspended_at = timezone.now()
        company.save()
        company.activate(plan=Plan.objects.get(slug="pro"))
        company.refresh_from_db()
        self.assertEqual(company.account_status, AccountStatus.ACTIVE)
        self.assertIsNone(company.reminder_sent_at)
        self.assertIsNone(company.suspended_at)
        self.assertEqual(company.subscription_plan.slug, "pro")

    def test_pedido_de_reativacao_so_para_conta_suspensa(self):
        company, owner = make_company(status=AccountStatus.ACTIVE)
        self.assertEqual(client_for(owner).post("/api/accounts/company/request-reactivation/").status_code, 400)
        company.account_status = AccountStatus.SUSPENDED
        company.save()
        resp = client_for(owner).post("/api/accounts/company/request-reactivation/")
        self.assertEqual(resp.status_code, 200)
        company.refresh_from_db()
        self.assertEqual(company.account_status, AccountStatus.PENDING_REACTIVATION)

    def test_superadmin_reativa_manualmente(self):
        company, _ = make_company(status=AccountStatus.PENDING_REACTIVATION)
        admin = User.objects.create_superuser(username="root", password="Senha-Forte-123", email="r@x.co")
        resp = client_for(admin).post(f"/api/accounts/admin/companies/{company.pk}/reactivate/")
        self.assertEqual(resp.status_code, 200)
        company.refresh_from_db()
        self.assertEqual(company.account_status, AccountStatus.ACTIVE)


class LifecycleTaskTests(TestCase):
    """D+30 -> lembrete; D+35 -> suspensão."""

    def test_antes_de_30_dias_nada_acontece(self):
        company, _ = make_company(activated_days_ago=29)
        check_account_lifecycle()
        company.refresh_from_db()
        self.assertEqual(company.account_status, AccountStatus.ACTIVE)

    def test_d30_envia_lembrete(self):
        company, _ = make_company(activated_days_ago=30)
        result = check_account_lifecycle()
        company.refresh_from_db()
        self.assertEqual(company.account_status, AccountStatus.PAYMENT_REMINDER)
        self.assertIsNotNone(company.reminder_sent_at)
        self.assertEqual(result["reminded"], 1)

    def test_lembrete_nao_e_repetido(self):
        company, _ = make_company(activated_days_ago=31)
        check_account_lifecycle()
        first = Company.objects.get(pk=company.pk).reminder_sent_at
        check_account_lifecycle()
        self.assertEqual(Company.objects.get(pk=company.pk).reminder_sent_at, first)

    def test_d35_suspende(self):
        company, _ = make_company(status=AccountStatus.PAYMENT_REMINDER, activated_days_ago=36)
        company.reminder_sent_at = timezone.now() - timedelta(days=5, minutes=1)
        company.save()
        result = check_account_lifecycle()
        company.refresh_from_db()
        self.assertEqual(company.account_status, AccountStatus.SUSPENDED)
        self.assertIsNotNone(company.suspended_at)
        self.assertEqual(result["suspended"], 1)

    def test_antes_dos_5_dias_de_carencia_nao_suspende(self):
        company, _ = make_company(status=AccountStatus.PAYMENT_REMINDER, activated_days_ago=33)
        company.reminder_sent_at = timezone.now() - timedelta(days=4)
        company.save()
        check_account_lifecycle()
        company.refresh_from_db()
        self.assertEqual(company.account_status, AccountStatus.PAYMENT_REMINDER)

    def test_duracao_do_plano_e_respeitada(self):
        plan = Plan.objects.get(slug="starter")
        plan.duration_days = 10
        plan.save()
        company, _ = make_company(activated_days_ago=11)
        check_account_lifecycle()
        company.refresh_from_db()
        self.assertEqual(company.account_status, AccountStatus.PAYMENT_REMINDER)


class PermissionTests(TestCase):
    """Estado da conta + plano + cargo, sempre verificados no backend."""

    def setUp(self):
        self.company, self.owner = make_company(plan_slug="starter")

    def test_dono_acessa_menu_incluido_no_plano(self):
        self.assertEqual(client_for(self.owner).get("/api/inventory/products/").status_code, 200)

    def test_menu_fora_do_plano_devolve_403_com_codigo(self):
        # `billing_sms` não faz parte do Starter
        resp = client_for(self.owner).get("/api/billing/sms-wallet/")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["code"], "plan_menu_not_included")

    def test_plano_pro_libera_o_menu(self):
        self.company.subscription_plan = Plan.objects.get(slug="pro")
        self.company.save()
        self.assertEqual(client_for(self.owner).get("/api/billing/sms-wallet/").status_code, 200)

    def test_conta_suspensa_bloqueia_tudo(self):
        self.company.account_status = AccountStatus.SUSPENDED
        self.company.save()
        resp = client_for(self.owner).get("/api/inventory/products/")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["code"], "account_suspended")

    def test_conta_pending_payment_bloqueia_funcionalidades(self):
        self.company.account_status = AccountStatus.PENDING_PAYMENT
        self.company.save()
        self.assertEqual(client_for(self.owner).get("/api/inventory/products/").status_code, 403)

    def test_payment_reminder_ainda_tem_acesso(self):
        self.company.account_status = AccountStatus.PAYMENT_REMINDER
        self.company.save()
        self.assertEqual(client_for(self.owner).get("/api/inventory/products/").status_code, 200)

    def test_funcionario_so_ve_o_que_o_cargo_permite(self):
        emp = make_employee(self.company, ["pos"])
        c = client_for(emp)
        self.assertEqual(c.get("/api/sales/sales/").status_code, 200)            # pos: permitido
        # o caixa pode PESQUISAR produtos (precisa deles no POS), mas não geri-los
        self.assertEqual(c.get("/api/inventory/products/").status_code, 200)
        self.assertEqual(c.post("/api/inventory/products/", {}, format="json").status_code, 403)
        self.assertEqual(c.get("/api/inventory/departments/").status_code, 403)

    def test_funcionario_sem_cargo_nao_acessa_nada_protegido(self):
        emp = User.objects.create_user(username="semcargo", password="Senha-Forte-123",
                                       company=self.company, status="active")
        self.assertEqual(client_for(emp).get("/api/sales/sales/").status_code, 403)

    def test_funcionario_nunca_acessa_telas_so_do_dono(self):
        emp = make_employee(self.company, ["employees", "roles"])  # menus só-do-dono: o cargo não os concede
        self.assertEqual(client_for(emp).get("/api/accounts/employees/").status_code, 403)

    def test_superadmin_com_empresa_tem_acesso_total(self):
        admin = User.objects.create_superuser(username="root", password="Senha-Forte-123", email="r@x.co")
        admin.company = self.company
        admin.save()
        self.assertEqual(client_for(admin).get("/api/billing/sms-wallet/").status_code, 200)

    def test_dono_nao_atribui_cargo_de_outra_empresa(self):
        other, _ = make_company(name="Outra", plan_slug="pro")
        foreign_role = Role.objects.create(company=other, name="Intruso", allowed_screens=["pos"])
        emp = User.objects.create_user(username="f1", password="Senha-Forte-123", company=self.company, status="pending")
        self.company.subscription_plan = Plan.objects.get(slug="pro")  # employees_manage precisa do menu
        self.company.save()
        resp = client_for(self.owner).patch(f"/api/accounts/employees/{emp.pk}/", {"role": foreign_role.pk}, format="json")
        self.assertEqual(resp.status_code, 400)


class AllowedMenusTests(TestCase):
    """/auth/me devolve a lista final de menus (fonte da verdade do frontend)."""

    def test_dono_starter_ve_so_menus_do_starter(self):
        company, owner = make_company(plan_slug="starter")
        menus = get_allowed_menus(owner)
        self.assertIn("pos", menus)
        self.assertNotIn("marketplace", menus)
        self.assertNotIn("employees", menus)

    def test_conta_nao_ativa_nao_tem_menus(self):
        company, owner = make_company(status=AccountStatus.PENDING_PAYMENT, plan_slug=None)
        self.assertEqual(get_allowed_menus(owner), [])

    def test_funcionario_recebe_dashboard_mais_menus_do_cargo(self):
        company, _ = make_company(plan_slug="starter")
        emp = make_employee(company, ["dashboard", "pos", "transactions"])
        menus = get_allowed_menus(emp)
        self.assertEqual(set(menus), {"dashboard", "pos", "transactions"})

    def test_me_inclui_estado_plano_e_menus(self):
        company, owner = make_company(plan_slug="business")
        data = client_for(owner).get("/api/accounts/auth/me/").json()
        self.assertEqual(data["account_status"], "active")
        self.assertEqual(data["plan"], "business")
        self.assertIn("warehouses", data["allowed_menus"])
        self.assertIsNotNone(data["next_due_at"])
