from getpass import getpass

from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts import memberships
from accounts.models import Company, User


class Command(BaseCommand):
    help = "Cria a empresa do cliente e o utilizador proprietário (instalação nova)."

    def add_arguments(self, parser):
        parser.add_argument("--company", required=True)
        parser.add_argument("--username", required=True)
        parser.add_argument("--billing", choices=Company.Billing.values, default=Company.Billing.LIFETIME)

    @transaction.atomic
    def handle(self, *args, company, username, billing, **options):
        if User.objects.filter(username__iexact=username).exists():
            raise CommandError("Esse utilizador já existe.")
        password = getpass("Palavra-passe do proprietário: ")
        validate_password(password, User(username=username))
        new_company = Company.objects.create(name=company, billing_cycle=billing)
        new_company.register_payment()  # primeiro período (sem efeito no pagamento único)
        owner = User.objects.create_user(username=username, password=password)
        memberships.add_member(owner, new_company, is_owner=True)
        self.stdout.write(self.style.SUCCESS(f"Empresa '{new_company}' e proprietário '{username}' criados."))
