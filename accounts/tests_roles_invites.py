"""
Testes de CARGOS/PERMISSÕES, CONVITES e VÁRIAS EMPRESAS por utilizador.
Rodar:  python manage.py test accounts
"""
from datetime import timedelta

from django.core import mail
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import ALL_MENUS, Company, Invitation, Membership, Role, User
from accounts.permissions import GRANTABLE_MENUS, OWNER_ONLY_MENUS, get_allowed_menus
from accounts.tests import client_for, make_company, make_employee
from inventory.models import Department, Product, TaxCategory


def items(response):
    """Lista de resultados, com ou sem paginação."""
    data = response.json()
    return data["results"] if isinstance(data, dict) and "results" in data else data


def add_product(company, barcode="1", name="Água"):
    dept = Department.objects.create(company=company, name=f"D-{barcode}")
    tax = TaxCategory.objects.create(company=company, name=f"T-{barcode}", percentage=0)
    return Product.objects.create(company=company, department=dept, tax_category=tax, barcode=barcode,
                                  name=name, sales_price=10, qty=5)


class PermissionCatalogTests(TestCase):
    def test_catalogo_cobre_todos_os_menus(self):
        """Se alguém acrescentar um menu a ALL_MENUS e esquecer de o classificar
        (atribuível a cargos OU só-do-dono), este teste falha."""
        classified = set(GRANTABLE_MENUS) | OWNER_ONLY_MENUS
        self.assertEqual(set(ALL_MENUS) - classified, set())

    def test_catalogo_so_mostra_menus_do_plano(self):
        company, owner = make_company(plan_slug="starter")
        groups = client_for(owner).get("/api/accounts/permissions/").json()["groups"]
        menus = {m for g in groups for m in g["menus"]}
        self.assertIn("pos", menus)
        self.assertNotIn("marketplace", menus)    # não está no Starter
        self.assertNotIn("employees", menus)      # só-do-dono nunca aparece

    def test_funcionario_nao_ve_o_catalogo(self):
        company, _ = make_company()
        emp = make_employee(company, ["dashboard"])
        self.assertEqual(client_for(emp).get("/api/accounts/permissions/").status_code, 403)


class RoleCrudTests(TestCase):
    def setUp(self):
        self.company, self.owner = make_company(plan_slug="pro")
        self.api = client_for(self.owner)

    def test_dono_cria_edita_e_elimina_cargo(self):
        r = self.api.post("/api/accounts/roles/", {"name": "Vendedor", "allowed_screens": ["dashboard", "pos"]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        rid = r.json()["id"]
        r = self.api.patch(f"/api/accounts/roles/{rid}/", {"allowed_screens": ["dashboard", "pos", "products"]}, format="json")
        self.assertEqual(r.json()["allowed_screens"], ["dashboard", "pos", "products"])
        self.assertEqual(self.api.delete(f"/api/accounts/roles/{rid}/").status_code, 204)

    def test_nao_aceita_menu_so_do_dono_nem_inexistente(self):
        for bad in (["employees"], ["settings"], ["billing_sms"], ["nao_existe"]):
            r = self.api.post("/api/accounts/roles/", {"name": "X", "allowed_screens": bad}, format="json")
            self.assertEqual(r.status_code, 400, bad)

    def test_nao_elimina_cargo_em_uso(self):
        emp = make_employee(self.company, ["dashboard"])
        role = emp.role
        r = self.api.delete(f"/api/accounts/roles/{role.pk}/")
        self.assertEqual(r.status_code, 400)
        self.assertTrue(Role.objects.filter(pk=role.pk).exists())

    def test_funcionario_nao_gere_cargos(self):
        emp = make_employee(self.company, ["dashboard", "pos"])
        self.assertEqual(client_for(emp).post("/api/accounts/roles/", {"name": "X", "allowed_screens": []}, format="json").status_code, 403)

    def test_cargos_de_outra_empresa_ficam_invisiveis(self):
        other, other_owner = make_company(name="Outra", plan_slug="pro")
        Role.objects.create(company=other, name="Secreto", allowed_screens=["pos"])
        names = [r["name"] for r in items(self.api.get("/api/accounts/roles/"))]
        self.assertNotIn("Secreto", names)


class SellerRoleEndToEndTests(TestCase):
    """O exemplo do pedido: cargo 'Vendedor'."""

    def setUp(self):
        self.company, self.owner = make_company(plan_slug="pro")
        self.seller = make_employee(self.company, ["dashboard", "pos", "transactions", "products", "customers"], username="vend")
        self.api = client_for(self.seller)

    def test_menus_do_vendedor(self):
        menus = self.api.get("/api/accounts/auth/me/").json()["allowed_menus"]
        self.assertEqual(set(menus), {"dashboard", "pos", "transactions", "products", "customers"})
        for blocked in ("accounts_receivable", "employees", "settings", "roles", "billing_sms"):
            self.assertNotIn(blocked, menus)

    def test_api_bloqueia_o_que_o_cargo_nao_permite(self):
        self.assertEqual(self.api.get("/api/sales/sales/").status_code, 200)
        self.assertEqual(self.api.get("/api/inventory/products/").status_code, 200)
        self.assertEqual(self.api.get("/api/accounts/employees/").status_code, 403)
        self.assertEqual(self.api.get("/api/accounts/roles/").status_code, 403)
        self.assertEqual(self.api.get("/api/accounts/company/me/").status_code, 403)
        self.assertEqual(self.api.get("/api/billing/sms-wallet/").status_code, 403)
        self.assertEqual(self.api.get("/api/payments/earnings/").status_code, 403)

    def test_dono_altera_o_cargo_e_o_efeito_e_imediato(self):
        owner_api = client_for(self.owner)
        r = owner_api.patch(f"/api/accounts/employees/{self.seller.pk}/", {"role": self.seller.role_id}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        Role.objects.filter(pk=self.seller.role_id).update(allowed_screens=["dashboard"])
        self.seller.refresh_from_db()
        menus = client_for(self.seller).get("/api/accounts/auth/me/").json()["allowed_menus"]
        self.assertEqual(menus, ["dashboard"])
        self.assertEqual(client_for(self.seller).get("/api/sales/sales/").status_code, 403)

    def test_trocar_o_cargo_do_funcionario(self):
        other_role = Role.objects.create(company=self.company, name="Gerente", allowed_screens=["dashboard", "reports"])
        r = client_for(self.owner).patch(f"/api/accounts/employees/{self.seller.pk}/", {"role": other_role.pk}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.seller.refresh_from_db()
        self.assertEqual(self.seller.role_id, other_role.pk)           # contexto do utilizador atualizado
        self.assertEqual(Membership.objects.get(user=self.seller, company=self.company).role_id, other_role.pk)


class InvitationTests(TestCase):
    def setUp(self):
        self.company, self.owner = make_company(plan_slug="pro")
        self.role = Role.objects.create(company=self.company, name="Vendedor", allowed_screens=["dashboard", "pos"])
        self.api = client_for(self.owner)
        self.guest = User.objects.create_user(username="convidado", password="Senha-Forte-123",
                                              email="ana@exemplo.co", status="active")

    def invite(self, **extra):
        body = {"role": self.role.pk, "email": "ana@exemplo.co", **extra}
        return self.api.post("/api/accounts/invitations/", body, format="json")

    def token(self):
        return Invitation.objects.get().token

    def test_cria_convite_pendente_envia_email_e_devolve_o_link(self):
        r = self.invite(invitee_name="Ana")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["status"], "pending")
        self.assertIn("/invite/", r.json()["link"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(self.token(), mail.outbox[0].body)

    def test_exige_email_ou_telefone(self):
        r = self.api.post("/api/accounts/invitations/", {"role": self.role.pk}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_cargo_de_outra_empresa_e_recusado(self):
        other, _ = make_company(name="Outra")
        foreign = Role.objects.create(company=other, name="Intruso", allowed_screens=["pos"])
        r = self.api.post("/api/accounts/invitations/", {"role": foreign.pk, "email": "a@b.co"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_funcionario_nao_convida(self):
        emp = make_employee(self.company, ["dashboard", "pos"])
        r = client_for(emp).post("/api/accounts/invitations/", {"role": self.role.pk, "email": "a@b.co"}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_pagina_publica_mostra_empresa_quem_convidou_cargo_e_permissoes(self):
        self.invite(invitee_name="Ana")
        data = APIClient().get(f"/api/accounts/invitations/token/{self.token()}/").json()   # sem login
        self.assertEqual(data["company_name"], self.company.name)
        self.assertEqual(data["invited_by_name"], self.owner.username)
        self.assertEqual(data["role"]["name"], "Vendedor")
        self.assertEqual(data["role"]["menus"], ["dashboard", "pos"])
        self.assertEqual(data["status"], "pending")
        self.assertNotIn("token", data)

    def test_token_invalido_devolve_404(self):
        r = APIClient().get("/api/accounts/invitations/token/nao-existe/")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["status"], "invalid")

    def test_aceitar_convite_entra_na_empresa_com_o_cargo(self):
        self.invite()
        r = client_for(self.guest).post(f"/api/accounts/invitations/token/{self.token()}/accept/")
        self.assertEqual(r.status_code, 200, r.content)
        self.guest.refresh_from_db()
        self.assertEqual(self.guest.company_id, self.company.pk)
        self.assertEqual(self.guest.role_id, self.role.pk)
        self.assertFalse(self.guest.is_company_owner)
        self.assertEqual(self.guest.status, "active")
        self.assertEqual(set(get_allowed_menus(self.guest)), {"dashboard", "pos"})
        inv = Invitation.objects.get()
        self.assertEqual(inv.status, "accepted")
        self.assertEqual(inv.accepted_by, self.guest)

    def test_convite_nao_pode_ser_aceite_duas_vezes(self):
        self.invite(email="", phone="258841234567")  # só telefone: qualquer pessoa autenticada pode aceitar
        t = self.token()
        self.assertEqual(client_for(self.guest).post(f"/api/accounts/invitations/token/{t}/accept/").status_code, 200)
        second = User.objects.create_user(username="outro", password="Senha-Forte-123", status="active")
        r = client_for(second).post(f"/api/accounts/invitations/token/{t}/accept/")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], "invitation_already_accepted")
        self.assertEqual(Membership.objects.filter(company=self.company).count(), 2)   # dono + convidado

    def test_convite_expirado(self):
        self.invite()
        Invitation.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
        t = self.token()
        self.assertEqual(APIClient().get(f"/api/accounts/invitations/token/{t}/").json()["status"], "expired")
        r = client_for(self.guest).post(f"/api/accounts/invitations/token/{t}/accept/")
        self.assertEqual(r.json()["code"], "invitation_expired")
        self.assertFalse(Membership.objects.filter(user=self.guest, company=self.company).exists())

    def test_convite_cancelado(self):
        r = self.invite()
        self.assertEqual(self.api.delete(f"/api/accounts/invitations/{r.json()['id']}/").status_code, 200)
        resp = client_for(self.guest).post(f"/api/accounts/invitations/token/{self.token()}/accept/")
        self.assertEqual(resp.json()["code"], "invitation_cancelled")

    def test_reenviar_renova_um_convite_expirado(self):
        r = self.invite()
        Invitation.objects.update(expires_at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.api.post(f"/api/accounts/invitations/{r.json()['id']}/resend/").status_code, 200)
        self.assertEqual(client_for(self.guest).post(f"/api/accounts/invitations/token/{self.token()}/accept/").status_code, 200)

    def test_convite_para_outro_email_e_recusado(self):
        self.invite(email="alguem@exemplo.co")
        r = client_for(self.guest).post(f"/api/accounts/invitations/token/{self.token()}/accept/")   # guest = ana@
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "invitation_email_mismatch")

    def test_aceitar_exige_sessao(self):
        self.invite()
        self.assertEqual(APIClient().post(f"/api/accounts/invitations/token/{self.token()}/accept/").status_code, 401)


class MultiCompanyTests(TestCase):
    """Funcionário da A que cria a sua própria empresa B: dados separados."""

    def setUp(self):
        self.company_a, self.owner_a = make_company(name="Empresa A", plan_slug="pro")
        self.worker = make_employee(self.company_a, ["dashboard", "pos", "products"], username="worker")
        self.api = client_for(self.worker)

    def test_funcionario_cria_a_sua_empresa_sem_perder_a_outra(self):
        r = self.api.post("/api/accounts/company/create/", {"name": "Empresa B"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.worker.refresh_from_db()
        company_b = Company.objects.get(name="Empresa B")
        self.assertEqual(self.worker.company_id, company_b.pk)          # passou a trabalhar na B
        self.assertTrue(self.worker.is_company_owner)                   # dono da B
        mine = {m["company_name"]: m for m in self.api.get("/api/accounts/companies/mine/").json()}
        self.assertEqual(set(mine), {"Empresa A", "Empresa B"})
        self.assertTrue(mine["Empresa B"]["is_owner"])
        self.assertFalse(mine["Empresa A"]["is_owner"])
        self.assertEqual(mine["Empresa A"]["role_name"], self.worker.memberships.get(company=self.company_a).role.name)

    def test_trocar_de_empresa_troca_cargo_e_permissoes(self):
        self.api.post("/api/accounts/company/create/", {"name": "Empresa B"}, format="json")
        # na B (dono, mas conta ainda pendente de aprovação) não tem menus
        self.assertEqual(self.api.get("/api/accounts/auth/me/").json()["allowed_menus"], [])
        r = self.api.post("/api/accounts/companies/switch/", {"company_id": self.company_a.pk}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        me = self.api.get("/api/accounts/auth/me/").json()
        self.assertFalse(me["is_company_owner"])
        self.assertEqual(set(me["allowed_menus"]), {"dashboard", "pos", "products"})   # cargo da A de volta

    def test_dados_nao_se_misturam_entre_empresas(self):
        add_product(self.company_a, "A1", "Produto da A")
        self.api.post("/api/accounts/company/create/", {"name": "Empresa B"}, format="json")
        company_b = Company.objects.get(name="Empresa B")
        add_product(company_b, "B1", "Produto da B")
        # Na B (conta ainda sem acesso) a API recusa; ativamos para comparar listagens
        company_b.account_status = "active"
        company_b.subscription_plan = self.company_a.subscription_plan
        company_b.save()
        self.worker.refresh_from_db()   # (no teste o objeto user é reutilizado: limpa a empresa em cache)
        names_b = [p["name"] for p in items(self.api.get("/api/inventory/products/"))]
        self.assertEqual(names_b, ["Produto da B"])
        self.api.post("/api/accounts/companies/switch/", {"company_id": self.company_a.pk}, format="json")
        names_a = [p["name"] for p in items(self.api.get("/api/inventory/products/"))]
        self.assertEqual(names_a, ["Produto da A"])

    def test_nao_troca_para_empresa_onde_nao_pertence(self):
        other, _ = make_company(name="Estranha")
        r = self.api.post("/api/accounts/companies/switch/", {"company_id": other.pk}, format="json")
        self.assertEqual(r.status_code, 403)
        self.worker.refresh_from_db()
        self.assertEqual(self.worker.company_id, self.company_a.pk)

    def test_nao_troca_para_pedido_pendente(self):
        other, _ = make_company(name="Pedido")
        r = self.api.post("/api/accounts/company/join/", {"invite_code": other.invite_code}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Membership.objects.get(user=self.worker, company=other).status, "pending")
        self.worker.refresh_from_db()
        self.assertEqual(self.worker.company_id, self.company_a.pk)     # continua na A
        self.assertEqual(self.api.post("/api/accounts/companies/switch/", {"company_id": other.pk}, format="json").status_code, 403)

    def test_funcionarios_listados_por_empresa(self):
        self.api.post("/api/accounts/company/create/", {"name": "Empresa B"}, format="json")
        # o dono da A vê o worker como funcionário da A (mesmo com a B ativa para o worker)
        emps = items(client_for(self.owner_a).get("/api/accounts/employees/"))
        self.assertEqual([e["username"] for e in emps], ["worker"])
        # e o worker, na B, não aparece em lado nenhum como funcionário da B (é o dono)
        company_b = Company.objects.get(name="Empresa B")
        self.assertEqual(Membership.objects.filter(company=company_b).count(), 1)

    def test_remover_funcionario_ativo_noutra_empresa_nao_o_expulsa_de_la(self):
        self.api.post("/api/accounts/company/create/", {"name": "Empresa B"}, format="json")
        r = client_for(self.owner_a).delete(f"/api/accounts/employees/{self.worker.pk}/")
        self.assertEqual(r.status_code, 204)
        self.assertFalse(Membership.objects.filter(user=self.worker, company=self.company_a).exists())
        self.worker.refresh_from_db()
        self.assertEqual(self.worker.company.name, "Empresa B")          # continua na B

    def test_convite_aceite_por_quem_ja_tem_outra_empresa(self):
        role = Role.objects.create(company=self.company_a, name="Caixa", allowed_screens=["dashboard", "pos"])
        # um dono de OUTRA empresa aceita o convite da A: fica com as duas
        c2, owner2 = make_company(name="Empresa C", plan_slug="pro")
        inv = client_for(self.owner_a).post("/api/accounts/invitations/", {"role": role.pk, "phone": "258841111111"}, format="json").json()
        token = Invitation.objects.get(pk=inv["id"]).token
        self.assertEqual(client_for(owner2).post(f"/api/accounts/invitations/token/{token}/accept/").status_code, 200)
        names = {m["company_name"] for m in client_for(owner2).get("/api/accounts/companies/mine/").json()}
        self.assertEqual(names, {"Empresa C", "Empresa A"})
