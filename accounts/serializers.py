from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from .models import Company, Membership, Role, User
from .permissions import GRANTABLE_MENUS, get_allowed_menus


class UserSerializer(serializers.ModelSerializer):
    company_name = serializers.SerializerMethodField()
    role_name = serializers.SerializerMethodField()
    is_superuser = serializers.BooleanField(read_only=True)
    allowed_menus = serializers.SerializerMethodField()
    license = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name", "phone", "company", "company_name",
                  "role", "role_name", "is_company_owner", "is_superuser", "status", "allowed_menus", "license"]
        read_only_fields = ["company", "role", "is_company_owner", "status"]

    def get_allowed_menus(self, obj):
        return get_allowed_menus(obj)

    def get_license(self, obj):
        if not obj.company_id:
            return None
        company = obj.company
        return {"active": company.has_access, "cycle": company.billing_cycle, "paid_until": company.paid_until}

    def get_company_name(self, obj):
        return obj.company.name if obj.company_id else None

    def get_role_name(self, obj):
        return obj.role.name if obj.role_id else None


class CompanySerializer(serializers.ModelSerializer):
    class Meta:
        model = Company
        fields = ["id", "name", "slug", "tax_id", "address", "phone", "email",
                  "billing_cycle", "paid_until", "invite_code", "is_active", "created_at"]
        # SEGURANÇA: a licença só é alterada pelo fornecedor, no /admin.
        read_only_fields = ["slug", "billing_cycle", "paid_until", "invite_code", "is_active", "created_at"]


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


class EmployeeCreateSerializer(serializers.Serializer):
    """O dono cria o acesso do funcionário (não há registo público)."""

    username = serializers.CharField(max_length=150, validators=[User.username_validator])
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32)
    password = serializers.CharField(write_only=True)
    role = serializers.PrimaryKeyRelatedField(queryset=Role.objects.all())

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("Este nome de utilizador já existe.")
        return value

    def validate_role(self, role):
        if role.company_id != self.context["request"].user.company_id:
            raise serializers.ValidationError("Cargo inválido para esta empresa.")
        return role

    def validate(self, attrs):
        validate_password(attrs["password"], User(username=attrs["username"]))
        return attrs


class MyCompanySerializer(serializers.ModelSerializer):
    """Uma empresa a que o utilizador pertence (para o seletor de empresa)."""

    company_id = serializers.IntegerField(read_only=True)
    company_name = serializers.CharField(source="company.name", read_only=True)
    role_name = serializers.SerializerMethodField()
    is_current = serializers.SerializerMethodField()

    class Meta:
        model = Membership
        fields = ["company_id", "company_name", "role_name", "is_owner", "status", "is_current"]

    def get_role_name(self, obj):
        return obj.role.name if obj.role_id else None

    def get_is_current(self, obj):
        return obj.company_id == self.context["request"].user.company_id
