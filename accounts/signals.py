# accounts/signals.py
import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models.signals import post_migrate, post_save
from django.dispatch import receiver

from .models import Company, Role, User


@receiver(post_migrate)
def create_default_superuser(sender, **kwargs):
    # Só roda quando o app 'accounts' terminar de migrar
    if sender.name != "accounts":
        return

    User = get_user_model()

    username = os.environ.get("DJANGO_SUPERUSER_USERNAME", "admin")
    email = os.environ.get("DJANGO_SUPERUSER_EMAIL", "admin@chanfarbilhar.co.mz")
    password = os.environ.get("DJANGO_SUPERUSER_PASSWORD")
    if not password:
        return  # sem DJANGO_SUPERUSER_PASSWORD não se cria nenhuma conta

    # ── Cria (ou corrige) o superusuário ──────────────────────────────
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
        print(f"✓ Superusuário '{username}' criado.")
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
        if user.status != "active":
            user.status = "active"
            changed = True
        if changed:
            user.save()
            print(f"✓ Superusuário '{username}' corrigido.")

@receiver(post_save, sender=User)
def keep_membership_in_sync(sender, instance, created, **kwargs):
    """O contexto do utilizador (empresa ativa) reflete-se na Membership.
    Garante que o código antigo, que só mexe em user.company/role/status,
    continua a funcionar com o modelo de várias empresas."""
    from .memberships import mirror_user_to_membership

    mirror_user_to_membership(instance)
