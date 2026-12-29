from django.db import transaction
from django.utils.translation import gettext_lazy as _
from rest_framework import generics, status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from notifications.tasks import send_sms

from . import memberships
from .models import Company, Membership, Role, User
from .permissions import PERMISSION_GROUPS, HasScreenPermission, IsCompanyOwner
from .serializers import (CompanySerializer, EmployeeCreateSerializer, EmployeeSerializer,
                          MyCompanySerializer, RoleSerializer, UserSerializer)
from .throttling import LoginThrottle


class LoginView(TokenObtainPairView):
    throttle_classes = [LoginThrottle]


class LogoutView(APIView):
    """Invalida o refresh token."""

    authentication_classes = []
    permission_classes = []

    def post(self, request):
        try:
            RefreshToken(request.data.get("refresh", "")).blacklist()
        except TokenError:
            pass  # já expirado ou inválido: não há nada a revogar
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)


class EmployeeViewSet(viewsets.ModelViewSet):
    """Funcionários da empresa ATIVA (listar, aprovar/atribuir cargo, remover).
    Só o dono acessa (menu "employees" é só-do-dono). Cada linha é a Membership
    do utilizador NESTA empresa — por isso quem trabalha em duas empresas aparece
    em ambas, cada uma com o seu cargo."""

    serializer_class = EmployeeSerializer
    permission_classes = [HasScreenPermission]
    required_screen = "employees"
    http_method_names = ["get", "post", "patch", "delete"]
    lookup_field = "user_id"  # a API continua a usar o id do utilizador

    def get_queryset(self):
        return (Membership.objects.filter(company=self.request.user.company)
                .exclude(user_id=self.request.user.id).select_related("user", "role", "company"))

    def create(self, request, *args, **kwargs):
        serializer = EmployeeCreateSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        role = data.pop("role")
        with transaction.atomic():
            user = User.objects.create_user(**data)
            membership = memberships.add_member(user, request.user.company, role=role)
        return Response(EmployeeSerializer(membership).data, status=status.HTTP_201_CREATED)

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
            raise ValidationError({"detail": _("Há funcionários com este cargo. Atribua-lhes outro cargo antes de eliminar."),
                                   "code": "role_in_use"})
        instance.delete()


class PermissionCatalogView(APIView):
    """Catálogo de permissões que o dono pode dar a um cargo."""

    permission_classes = [IsCompanyOwner]

    def get(self, request):
        return Response({"groups": [{"group": g, "menus": menus} for g, menus in PERMISSION_GROUPS]})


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
