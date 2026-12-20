from django.utils.translation import gettext_lazy as _
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from rest_framework import generics, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from notifications.tasks import send_sms

from . import memberships
from .models import AccountStatus, Company, Invitation, Membership, Plan, Role, User
from .permissions import (GRANTABLE_MENUS, PERMISSION_GROUPS, HasScreenPermission, IsCompanyMember,
                          IsCompanyOwner, IsSuperAdmin)
from .serializers import (AdminCompanySerializer, CompanySerializer,
                           CreateCompanySerializer, EmployeeSerializer,
                           InvitationCreateSerializer, InvitationPublicSerializer,
                           InvitationSerializer, JoinCompanySerializer, MyCompanySerializer,
                           PlanSerializer, RegisterSerializer, RoleSerializer, UserSerializer)


class RegisterView(generics.CreateAPIView):
    """Cria a conta do usuário (ainda sem empresa - o próximo passo no
    frontend é criar ou entrar numa empresa)."""

    queryset = User.objects.all()
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]

    def create(self, request, *args, **kwargs):
        response = super().create(request, *args, **kwargs)
        user = User.objects.get(pk=response.data["id"])
        if user.phone:
            send_sms(
                user.phone,
                _("Bem-vindo(a) ao POS Pro! Sua conta foi criada com sucesso."),
                event="account_created",
            )
        return response


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)


class CreateCompanyView(generics.CreateAPIView):
    """Cria uma empresa NOVA e independente. Um utilizador que já é funcionário
    (ou dono) de outra empresa também pode criar a sua: fica com as duas e passa a
    trabalhar na nova. Os dados de cada empresa continuam totalmente separados."""

    serializer_class = CreateCompanySerializer
    permission_classes = [IsAuthenticated]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            company = serializer.save()
            # cargo "Proprietário" com todas as permissões atribuíveis (informativo; o dono tem tudo do plano)
            Role.objects.create(company=company, name=_("Proprietário"), allowed_screens=list(GRANTABLE_MENUS))
            memberships.add_member(request.user, company, role=None, is_owner=True)

        if company.phone:
            send_sms(
                company.phone,
                _("Empresa '%(name)s' criada com sucesso no POS Pro!") % {"name": company.name},
                event="company_created",
                company=company,
            )
        return Response(CompanySerializer(company).data, status=status.HTTP_201_CREATED)


class JoinCompanyView(generics.GenericAPIView):
    """Pedido de entrada numa empresa pelo CÓDIGO da empresa (o dono aprova depois).
    Quem já trabalha noutra empresa mantém-na ativa; o pedido fica pendente."""

    serializer_class = JoinCompanySerializer
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        company = Company.objects.get(invite_code=serializer.validated_data["invite_code"])
        user = request.user
        if Membership.objects.filter(user=user, company=company).exists():
            return Response({"detail": _("Você já pertence a esta empresa."), "code": "already_member"},
                            status=status.HTTP_400_BAD_REQUEST)
        if user.company_id and user.status == "active":
            # tem outra empresa ativa: só regista o pedido, sem mudar de empresa
            Membership.objects.create(user=user, company=company, status=Membership.Status.PENDING)
        else:
            user.company = company
            user.status = "pending"
            user.save()  # o sinal cria a Membership pendente
        return Response({"detail": _("Solicitação enviada. Aguarde a aprovação do proprietário.")})


class EmployeeViewSet(viewsets.ModelViewSet):
    """Funcionários da empresa ATIVA (listar, aprovar/atribuir cargo, remover).
    Só o dono acessa (menu "employees" é só-do-dono). Cada linha é a Membership
    do utilizador NESTA empresa — por isso quem trabalha em duas empresas aparece
    em ambas, cada uma com o seu cargo."""

    serializer_class = EmployeeSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "employees"
    http_method_names = ["get", "patch", "delete"]
    lookup_field = "user_id"  # a API continua a usar o id do utilizador

    def get_queryset(self):
        return (Membership.objects.filter(company=self.request.user.company)
                .exclude(user_id=self.request.user.id).select_related("user", "role", "company"))

    def perform_update(self, serializer):
        membership = serializer.save()
        if membership.role_id and membership.status == Membership.Status.PENDING:
            membership.status = Membership.Status.ACTIVE
            membership.save()  # (sincroniza o contexto do utilizador se esta for a empresa ativa)
            if membership.user.phone:
                send_sms(
                    membership.user.phone,
                    _("Seu acesso à empresa %(name)s foi aprovado!") % {"name": membership.company.name},
                    event="employee_approved",
                    company=membership.company,
                )
        else:
            membership.save()  # troca de cargo: reflete-se logo no contexto do utilizador

    def perform_destroy(self, instance):
        memberships.remove_member(instance.user, instance.company)


class RoleViewSet(viewsets.ModelViewSet):
    serializer_class = RoleSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "roles"

    def get_queryset(self):
        return Role.objects.filter(company=self.request.user.company)

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)

    def perform_destroy(self, instance):
        # Apagar um cargo em uso deixaria funcionários sem acesso sem aviso:
        # recusamos e pedimos para mudar o cargo deles primeiro.
        if Membership.objects.filter(role=instance).exists():
            from rest_framework.exceptions import ValidationError

            raise ValidationError({"detail": _("Há funcionários com este cargo. Atribua-lhes outro cargo antes de eliminar."),
                                   "code": "role_in_use"})
        instance.delete()


class PermissionCatalogView(APIView):
    """GET /api/accounts/permissions/ — o catálogo de permissões que o dono pode
    dar a um cargo: grupos de menus, já filtrados pelo PLANO da empresa (não faz
    sentido oferecer o que o plano não inclui)."""

    permission_classes = [IsCompanyOwner]

    def get(self, request):
        plan_menus = set(request.user.company.plan_menus)
        groups = [
            {"group": group, "menus": [m for m in menus if m in plan_menus]}
            for group, menus in PERMISSION_GROUPS
        ]
        return Response({"groups": [g for g in groups if g["menus"]]})


class CompanyDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = CompanySerializer
    permission_classes = [HasScreenPermission]
    required_screen = "settings"

    def get_object(self):
        return self.request.user.company


# =====================================================================
# VÁRIAS EMPRESAS: listar e trocar a empresa ativa
# =====================================================================
class MyCompaniesView(generics.ListAPIView):
    """GET /api/accounts/companies/mine/ — empresas a que o utilizador pertence."""

    serializer_class = MyCompanySerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def get_queryset(self):
        return Membership.objects.filter(user=self.request.user).select_related("company", "role")


class SwitchCompanyView(APIView):
    """POST /api/accounts/companies/switch/ {company_id} — muda a empresa ativa.
    Só para empresas onde o utilizador está ATIVO (nunca para pedidos pendentes)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        company = Company.objects.filter(pk=request.data.get("company_id")).first()
        try:
            if company is None:
                raise Membership.DoesNotExist
            memberships.switch_company(request.user, company)
        except Membership.DoesNotExist:
            return Response({"detail": _("Não pertence a esta empresa."), "code": "not_a_member"},
                            status=status.HTTP_403_FORBIDDEN)
        return Response(UserSerializer(request.user).data)


# =====================================================================
# CONVITES
# =====================================================================
def _send_invitation(invitation: Invitation):
    """Entrega o convite por SMS e/ou email, com o link da página de convite."""
    link = f"{settings.FRONTEND_URL.rstrip('/')}/invite/{invitation.token}"
    company = invitation.company
    inviter = invitation.invited_by.get_full_name() or invitation.invited_by.username
    text = _("%(inviter)s convidou-o(a) para a empresa %(company)s no POS Pro. Aceite aqui: %(link)s") % {
        "inviter": inviter, "company": company.name, "link": link}
    if invitation.phone:
        send_sms(invitation.phone, text, event="other", company=company)
    if invitation.email:
        send_mail(
            subject=_("Convite para a empresa %(company)s") % {"company": company.name},
            message=text, from_email=None, recipient_list=[invitation.email], fail_silently=True,
        )


class InvitationViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin,
                        viewsets.GenericViewSet):
    """Convites da empresa (só o dono): criar, listar, cancelar (DELETE) e reenviar."""

    serializer_class = InvitationSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "employees"

    def get_queryset(self):
        return Invitation.objects.filter(company=self.request.user.company).select_related("role", "invited_by")

    def create(self, request, *args, **kwargs):
        serializer = InvitationCreateSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        invitation = Invitation.objects.create(
            company=request.user.company, invited_by=request.user, role=d["role"],
            invitee_name=d.get("invitee_name", ""), email=d.get("email", ""), phone=d.get("phone", ""),
            expires_at=timezone.now() + timedelta(days=settings.INVITATION_TTL_DAYS),
        )
        _send_invitation(invitation)
        return Response(InvitationSerializer(invitation).data, status=status.HTTP_201_CREATED)

    def destroy(self, request, *args, **kwargs):
        """Cancelar = marcar como cancelado (o link deixa de funcionar)."""
        invitation = self.get_object()
        if invitation.status != Invitation.Status.PENDING:
            return Response({"detail": _("Só convites pendentes podem ser cancelados."), "code": "invalid_state"},
                            status=status.HTTP_400_BAD_REQUEST)
        invitation.status = Invitation.Status.CANCELLED
        invitation.save(update_fields=["status"])
        return Response(InvitationSerializer(invitation).data)

    @action(detail=True, methods=["post"])
    def resend(self, request, pk=None):
        """Reenvia e renova a validade (útil para convites expirados)."""
        invitation = self.get_object()
        if invitation.status not in (Invitation.Status.PENDING, Invitation.Status.CANCELLED) and \
                invitation.effective_status != Invitation.Status.EXPIRED:
            return Response({"detail": _("Este convite já foi aceite."), "code": "invalid_state"},
                            status=status.HTTP_400_BAD_REQUEST)
        invitation.status = Invitation.Status.PENDING
        invitation.expires_at = timezone.now() + timedelta(days=settings.INVITATION_TTL_DAYS)
        invitation.save(update_fields=["status", "expires_at"])
        _send_invitation(invitation)
        return Response(InvitationSerializer(invitation).data)


class InvitationDetailView(APIView):
    """GET /api/accounts/invitations/token/<token>/ — PÚBLICO. A página do convite
    mostra empresa, quem convidou, cargo e permissões. O token é o segredo."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, token):
        invitation = Invitation.objects.select_related("company", "invited_by", "role").filter(token=token).first()
        if invitation is None:
            return Response({"detail": _("Convite inválido."), "code": "invitation_invalid", "status": "invalid"},
                            status=status.HTTP_404_NOT_FOUND)
        return Response(InvitationPublicSerializer(invitation).data)


class InvitationAcceptView(APIView):
    """POST /api/accounts/invitations/token/<token>/accept/ — o convidado (com sessão
    iniciada) confirma. Cria a Membership com o cargo do convite e passa a trabalhar
    nessa empresa. Um convite só pode ser aceite UMA vez."""

    permission_classes = [IsAuthenticated]

    def post(self, request, token):
        with transaction.atomic():
            # trava a linha: dois cliques/pedidos simultâneos não aceitam duas vezes
            invitation = (Invitation.objects.select_for_update().filter(token=token).first())
            if invitation is None:
                return self._error("invitation_invalid", _("Convite inválido."), 404)
            state = invitation.effective_status
            if state == Invitation.Status.ACCEPTED:
                return self._error("invitation_already_accepted", _("Este convite já foi aceite."), 400)
            if state == Invitation.Status.CANCELLED:
                return self._error("invitation_cancelled", _("Este convite foi cancelado."), 400)
            if state == Invitation.Status.EXPIRED:
                return self._error("invitation_expired", _("Este convite expirou. Peça um novo ao proprietário."), 400)

            user = request.user
            if invitation.email and user.email and invitation.email.lower() != user.email.lower():
                return self._error("invitation_email_mismatch",
                                   _("Este convite foi enviado para outro email."), 403)
            if Membership.objects.filter(user=user, company=invitation.company, status="active").exists():
                return self._error("already_member", _("Você já pertence a esta empresa."), 400)

            memberships.add_member(user, invitation.company, role=invitation.role, is_owner=False)
            invitation.status = Invitation.Status.ACCEPTED
            invitation.accepted_by = user
            invitation.accepted_at = timezone.now()
            invitation.save(update_fields=["status", "accepted_by", "accepted_at"])

        return Response(UserSerializer(request.user).data)

    @staticmethod
    def _error(code, message, http_status):
        return Response({"detail": message, "code": code}, status=http_status)


# =====================================================================
# PLANOS, APROVAÇÃO E REATIVAÇÃO DA CONTA
# =====================================================================
class PlanListView(generics.ListAPIView):
    """Lista pública dos planos ATIVOS (a landing e a tela de planos usam
    isto — assim os preços vêm sempre da base de dados, nunca do código)."""

    serializer_class = PlanSerializer
    permission_classes = [AllowAny]
    pagination_class = None  # são poucos planos; devolve lista simples

    def get_queryset(self):
        return Plan.objects.filter(is_active=True).prefetch_related("method_prices")


class RequestReactivationView(APIView):
    """O dono de uma conta SUSPENSA pede reativação:
    suspended -> pending_reactivation. Depois a conta volta a `active` com
    um novo pagamento (webhook) OU por aprovação manual do superadmin."""

    permission_classes = [IsCompanyOwner]

    def post(self, request):
        company = request.user.company
        if not company.request_reactivation():
            return Response(
                {"detail": _("Só contas suspensas podem pedir reativação."), "code": "invalid_state"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(CompanySerializer(company).data)


class SuperadminCompanyViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Painel do superadmin sobre as contas dos clientes.

    GET  /api/accounts/admin/companies/?status=pending_approval
    POST /api/accounts/admin/companies/<id>/approve/     (pending_approval -> pending_payment)
    POST /api/accounts/admin/companies/<id>/reactivate/  (reativação MANUAL -> active)
    """

    serializer_class = AdminCompanySerializer
    permission_classes = [IsSuperAdmin]

    def get_queryset(self):
        qs = Company.objects.select_related("subscription_plan").order_by("-created_at")
        wanted = self.request.query_params.get("status")
        if wanted:
            qs = qs.filter(account_status=wanted)
        return qs

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        company = self.get_object()
        if not company.approve():
            return Response({"detail": _("A conta não está aguardando aprovação."), "code": "invalid_state"},
                            status=status.HTTP_400_BAD_REQUEST)
        send_sms(
            company.owner_phone,
            _("A sua conta no POS Pro foi aprovada! Escolha um plano e efetue o pagamento para começar."),
            event="other", company=company,
        )
        return Response(AdminCompanySerializer(company).data)

    @action(detail=True, methods=["post"])
    def reactivate(self, request, pk=None):
        """Opção A da reativação: o superadmin reativa sem novo pagamento.
        Mantém o plano atual e reinicia o ciclo de cobrança."""
        company = self.get_object()
        if company.account_status not in (AccountStatus.SUSPENDED, AccountStatus.PENDING_REACTIVATION):
            return Response({"detail": _("A conta não está suspensa."), "code": "invalid_state"},
                            status=status.HTTP_400_BAD_REQUEST)
        if not company.subscription_plan_id:
            return Response({"detail": _("A conta não tem plano associado."), "code": "no_plan"},
                            status=status.HTTP_400_BAD_REQUEST)
        company.activate()
        return Response(AdminCompanySerializer(company).data)
