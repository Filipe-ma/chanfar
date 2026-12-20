from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from .models import PAYMENT_TERMS, Company, Invitation, Membership, Plan, Role, User, term_days
from .permissions import GRANTABLE_MENUS, OWNER_ONLY_MENUS, PERMISSION_GROUPS, get_allowed_menus


class PlanSerializer(serializers.ModelSerializer):
    """Plano exposto ao frontend (listagem pública e dentro de /auth/me).
    `available_methods` traz o preço de cada método (M-Pesa, e-Mola, ...)."""

    available_methods = serializers.SerializerMethodField()
    terms = serializers.SerializerMethodField()

    class Meta:
        model = Plan
        fields = ["id", "slug", "name", "description", "badge", "color", "price",
                  "currency", "duration_days", "menus", "max_employees", "max_products",
                  "available_methods", "terms"]
        read_only_fields = fields

    def get_terms(self, obj):
        """Períodos que o cliente pode pagar de uma vez e os dias de acesso de cada um."""
        return [{"months": m, "days": term_days(obj, m)} for m in PAYMENT_TERMS]

    def get_available_methods(self, obj):
        # preço como string (Decimal) para não perder precisão no JSON
        return [{"method": m["method"], "price": str(m["price"]), "currency": m["currency"]}
                for m in obj.available_methods()]


class UserSerializer(serializers.ModelSerializer):
    company_name = serializers.SerializerMethodField()
    role_name = serializers.SerializerMethodField()
    # --- campos novos: estado da conta, plano e menus efetivos ---------
    is_superuser = serializers.BooleanField(read_only=True)
    account_status = serializers.SerializerMethodField()
    plan = serializers.SerializerMethodField()
    allowed_menus = serializers.SerializerMethodField()
    activated_at = serializers.SerializerMethodField()
    next_due_at = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name", "phone",
                  "company", "company_name", "role", "role_name",
                  "is_company_owner", "is_superuser", "status",
                  "account_status", "plan", "allowed_menus", "activated_at", "next_due_at"]
        read_only_fields = ["company", "role", "is_company_owner", "status"]

    def get_account_status(self, obj):
        return obj.company.account_status if obj.company_id else None

    def get_plan(self, obj):
        # Slug do plano (string) — o frontend usa para mostrar o nome do plano.
        if obj.company_id and obj.company.subscription_plan_id:
            return obj.company.subscription_plan.slug
        return None

    def get_allowed_menus(self, obj):
        # Já considera estado da conta + plano + cargo (ver permissions.py).
        return get_allowed_menus(obj)

    def get_activated_at(self, obj):
        return obj.company.activated_at if obj.company_id else None

    def get_next_due_at(self, obj):
        return obj.company.next_due_at if obj.company_id else None

    def get_company_name(self, obj):
        return obj.company.name if obj.company_id else None

    def get_role_name(self, obj):
        return obj.role.name if obj.role_id else None


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, validators=[validate_password])

    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name", "phone", "password"]

    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class CompanySerializer(serializers.ModelSerializer):
    subscription_plan = PlanSerializer(read_only=True)

    class Meta:
        model = Company
        fields = ["id", "name", "slug", "tax_id", "address", "phone", "email",
                  "plan", "subscription_plan", "account_status", "activated_at", "next_due_at",
                  "invite_code", "is_active", "created_at"]
        # SEGURANÇA: o cliente NUNCA altera plano nem estado da conta por aqui.
        read_only_fields = ["slug", "plan", "subscription_plan", "account_status", "activated_at",
                            "next_due_at", "invite_code", "is_active", "created_at"]


class CreateCompanySerializer(serializers.ModelSerializer):
    """Criação da empresa. O campo `plan` foi REMOVIDO de propósito: o
    plano é escolhido depois da aprovação e é definido pelo pagamento,
    nunca pelo corpo do pedido."""

    class Meta:
        model = Company
        fields = ["name", "tax_id", "address", "phone", "email"]


class AdminCompanySerializer(serializers.ModelSerializer):
    """Visão do superadmin sobre as contas (lista de aprovações etc.)."""

    subscription_plan = PlanSerializer(read_only=True)
    owner_name = serializers.SerializerMethodField()

    class Meta:
        model = Company
        fields = ["id", "name", "email", "phone", "tax_id", "account_status", "subscription_plan",
                  "owner_name", "approved_at", "activated_at", "reminder_sent_at",
                  "suspended_at", "created_at"]
        read_only_fields = fields

    def get_owner_name(self, obj):
        owner = obj.employees.filter(is_company_owner=True).first()
        return (owner.get_full_name() or owner.username) if owner else None


class JoinCompanySerializer(serializers.Serializer):
    invite_code = serializers.CharField(max_length=8)

    def validate_invite_code(self, value):
        value = value.strip().upper()
        if not Company.objects.filter(invite_code=value, is_active=True).exists():
            raise serializers.ValidationError("Código de convite inválido.")
        return value


class RoleSerializer(serializers.ModelSerializer):
    """Cargo = nome + lista de MENUS permitidos (chaves do catálogo único)."""

    class Meta:
        model = Role
        fields = ["id", "name", "allowed_screens"]

    def validate_allowed_screens(self, value):
        invalid = [m for m in value if m not in GRANTABLE_MENUS]
        if invalid:
            # inclui os menus só-do-dono: nunca podem ser dados a um funcionário
            raise serializers.ValidationError(f"Permissões inválidas: {', '.join(invalid)}")
        # sem duplicados, mantendo a ordem
        return list(dict.fromkeys(value))


class EmployeeSerializer(serializers.ModelSerializer):
    """Funcionário DENTRO de uma empresa = a Membership dessa empresa.
    `id` continua a ser o id do utilizador (a API do frontend não muda)."""

    id = serializers.IntegerField(source="user_id", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    email = serializers.CharField(source="user.email", read_only=True)
    first_name = serializers.CharField(source="user.first_name", read_only=True)
    last_name = serializers.CharField(source="user.last_name", read_only=True)
    phone = serializers.CharField(source="user.phone", read_only=True)
    role = serializers.PrimaryKeyRelatedField(queryset=Role.objects.all(), allow_null=True, required=False)
    role_name = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = ["id", "username", "email", "first_name", "last_name", "phone", "role", "role_name", "status"]
        read_only_fields = ["status"]

    def validate_role(self, role):
        # SEGURANÇA: impede atribuir um cargo de OUTRA empresa a um funcionário.
        request = self.context.get("request")
        if role is not None and request is not None and role.company_id != request.user.company_id:
            raise serializers.ValidationError("Cargo inválido para esta empresa.")
        return role

    def get_role_name(self, obj):
        return obj.role.name if obj.role_id else None


class MyCompanySerializer(serializers.ModelSerializer):
    """Uma empresa a que o utilizador pertence (para o seletor de empresa)."""

    company_id = serializers.IntegerField(read_only=True)
    company_name = serializers.CharField(source="company.name", read_only=True)
    role_name = serializers.SerializerMethodField()
    account_status = serializers.CharField(source="company.account_status", read_only=True)
    is_current = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = ["company_id", "company_name", "role_name", "is_owner", "status", "account_status", "is_current"]

    def get_role_name(self, obj):
        return obj.role.name if obj.role_id else None

    def get_is_current(self, obj):
        return obj.company_id == self.context["request"].user.company_id


# ---------------------------------------------------------------------
# Convites
# ---------------------------------------------------------------------
class InvitationCreateSerializer(serializers.Serializer):
    role = serializers.PrimaryKeyRelatedField(queryset=Role.objects.all())
    invitee_name = serializers.CharField(required=False, allow_blank=True, max_length=120)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32)

    def validate_role(self, role):
        if role.company_id != self.context["request"].user.company_id:
            raise serializers.ValidationError("Cargo inválido para esta empresa.")
        return role

    def validate(self, attrs):
        if not attrs.get("email") and not attrs.get("phone"):
            raise serializers.ValidationError({"email": "Informe o email ou o telefone de quem vai receber o convite."})
        return attrs


class InvitationSerializer(serializers.ModelSerializer):
    """Visão do DONO sobre os convites que enviou."""

    status = serializers.CharField(source="effective_status", read_only=True)
    role_name = serializers.SerializerMethodField()
    link = serializers.SerializerMethodField()

    class Meta:
        model = Invitation
        fields = ["id", "invitee_name", "email", "phone", "role", "role_name", "status", "expires_at",
                  "created_at", "accepted_at", "link"]
        read_only_fields = fields

    def get_role_name(self, obj):
        return obj.role.name if obj.role_id else None

    def get_link(self, obj):
        from django.conf import settings

        return f"{settings.FRONTEND_URL.rstrip('/')}/invite/{obj.token}"


class InvitationPublicSerializer(serializers.ModelSerializer):
    """O que o CONVIDADO vê na página do convite (acesso por token secreto).
    Não expõe dados sensíveis: só o necessário para decidir aceitar."""

    status = serializers.CharField(source="effective_status", read_only=True)
    company_name = serializers.CharField(source="company.name", read_only=True)
    invited_by_name = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()

    class Meta:
        model = Invitation
        fields = ["company_name", "invited_by_name", "invitee_name", "role", "status", "expires_at"]

    def get_invited_by_name(self, obj):
        u = obj.invited_by
        return (u.get_full_name() or u.username) if u else None

    def get_role(self, obj):
        if not obj.role_id:
            return None
        menus = [m for m in obj.role.allowed_screens if m in GRANTABLE_MENUS]
        return {"name": obj.role.name, "menus": menus}
