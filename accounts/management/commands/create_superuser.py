from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Cria ou corrige o superusuário a partir das configurações"

    def handle(self, *args, **options):
        User = get_user_model()

        username = getattr(settings, "DJANGO_SUPERUSER_USERNAME", "admin")
        email = getattr(settings, "DJANGO_SUPERUSER_EMAIL", "admin@chanfarbilhar.co.mz")
        password = getattr(settings, "DJANGO_SUPERUSER_PASSWORD", "")
        if not password:
            self.stdout.write(
                self.style.WARNING("DJANGO_SUPERUSER_PASSWORD não definida; nada a fazer.")
            )
            return

        user = User.objects.filter(username=username).first()

        if not user:
            user = User.objects.create_superuser(
                username=username,
                email=email,
                password=password,
            )
            user.status = "active"
            user.first_name = "Super"
            user.last_name = "Admin"
            user.save()
            self.stdout.write(self.style.SUCCESS(f"✓ Superusuário '{username}' criado."))
        else:
            changed = False
            if not user.is_superuser:
                user.is_superuser = True
                changed = True
            if not user.is_staff:
                user.is_staff = True
                changed = True
            if not user.is_active:
                user.is_active = True
                changed = True
            if getattr(user, "status", None) != "active":
                user.status = "active"
                changed = True
            if changed:
                user.save()
                self.stdout.write(
                    self.style.SUCCESS(f"✓ Superusuário '{username}' corrigido.")
                )
            else:
                self.stdout.write(f"Superusuário '{username}' já está OK.")