"""
Settings do backend (Django REST Framework, consumido pelo Next.js).
Versão com configuração hardcoded para deploy no Render (sem .env).
"""
import json
import os
import sys
from datetime import timedelta
from pathlib import Path

import dj_database_url
from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured
from decouple import config

BASE_DIR = Path(__file__).resolve().parent.parent


# ── Helpers ────────────────────────────────────────────────────────────
def _list(name: str) -> list:
    """Lê lista separada por vírgula do .env (fallback vazio)."""
    return [v.strip() for v in config(name, default="").split(",") if v.strip()]


# ── Ambiente ───────────────────────────────────────────────────────────
# Produção no Render: DEBUG=0. Para dev local, mude para True.
DEBUG = False
TESTING = "test" in sys.argv

# Chave gerada para produção. Substitua por uma sua:
#   python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
SECRET_KEY = "django-insecure-troque-esta-chave-por-uma-gerada-com-get_random_secret_key-9f3a7c2e1b8d4f6a"

if not (DEBUG or TESTING) and (len(SECRET_KEY) < 32 or SECRET_KEY.startswith("django-insecure")):
    raise ImproperlyConfigured(
        "Defina uma SECRET_KEY aleatória com pelo menos 32 caracteres e sem o prefixo 'django-insecure'."
    )

# ── Hosts / CSRF ───────────────────────────────────────────────────────
_RENDER_HOST = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")

ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    "chanfarbilhar.osm.co.mz",
    "chanfar-prpt.onrender.com",  # ajuste para o nome real do seu serviço no Render
]
if _RENDER_HOST and _RENDER_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(_RENDER_HOST)

# O admin do Django usa cookies/CSRF; a app usa o proxy do Next.
CSRF_TRUSTED_ORIGINS = [
    "https://chanfarbilhar.osm.co.mz",
    "https://chanfar-prpt.onrender.com",  # ajuste para o nome real do seu serviço no Render
]
if _RENDER_HOST:
    _render_origin = f"https://{_RENDER_HOST}"
    if _render_origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_render_origin)

# Dias de tolerância depois de "pago até", antes de bloquear.
LICENSE_GRACE_DAYS = 5


# ── Apps ───────────────────────────────────────────────────────────────
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "django_celery_results",
    "drf_spectacular",

    "accounts.apps.AccountsConfig",
    "inventory",
    "sales",
    "suppliers",
    "maintenance",
    "billing",
    "finance",
    "notifications",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

AUTH_USER_MODEL = "accounts.User"


# ── BASE DE DADOS ──────────────────────────────────────────────────────
# Supabase (novo projeto) — pooler session mode (porta 5432) recomendado para Django.
# Senha com '@' percent-encoded como '%40'.
# Se preferir transaction mode (6543), troque a porta e adicione
# DISABLE_SERVER_SIDE_CURSORS=True em OPTIONS.
_DATABASE_URL = (
    "postgresql://postgres.uxymyvgzvcnztpqpcbuj:Aventureiro%402020"
    "@aws-1-eu-west-2.pooler.supabase.com:5432/postgres"
)

if _DATABASE_URL:
    DATABASES = {
        "default": dj_database_url.parse(
            _DATABASE_URL,
            conn_max_age=600,
            conn_health_checks=True,
        )
    }
    DATABASES["default"].setdefault("OPTIONS", {})
    DATABASES["default"]["OPTIONS"].setdefault("sslmode", "require")
    # Pooler em transaction mode (6543) não suporta cursores server-side:
    # DATABASES["default"]["OPTIONS"]["DISABLE_SERVER_SIDE_CURSORS"] = True
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }


# ── Password validators ────────────────────────────────────────────────
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# ── i18n / TZ ──────────────────────────────────────────────────────────
LANGUAGE_CODE = "pt"
LANGUAGES = [("pt", "Português"), ("en", "English")]
TIME_ZONE = "Africa/Maputo"
USE_I18N = True
USE_TZ = True


# ── Static ─────────────────────────────────────────────────────────────
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ── Segurança HTTP ─────────────────────────────────────────────────────
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True

if not (DEBUG or TESTING):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True


# ── DRF + JWT ──────────────────────────────────────────────────────────
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": (
        "rest_framework.permissions.IsAuthenticated",
    ),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_THROTTLE_RATES": {"login": "10/min"},
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

if not DEBUG:
    REST_FRAMEWORK["DEFAULT_RENDERER_CLASSES"] = (
        "rest_framework.renderers.JSONRenderer",
    )

SPECTACULAR_SETTINGS = {
    "TITLE": "POS Pro API",
    "DESCRIPTION": "API do backend multiempresa (Django) consumida pelo frontend Next.js.",
    "VERSION": "1.0.0",
}


# ── Storage ────────────────────────────────────────────────────────────
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}


# ── Celery / Redis ─────────────────────────────────────────────────────
CELERY_BROKER_URL = "redis://localhost:6379/0"
CELERY_RESULT_BACKEND = "django-db"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_ALWAYS_EAGER = True  # sem worker/Redis em prod; tasks rodam síncronas
if TESTING:
    CELERY_TASK_ALWAYS_EAGER = True

CELERY_BEAT_SCHEDULE = {
    "reconcile-pending-payments": {
        "task": "billing.tasks.reconcile_pending_payments",
        "schedule": crontab(minute="*/10"),
    },
}


# ── SMS ────────────────────────────────────────────────────────────────
SMS_PROVIDER = "mock"
SMS_GATEWAY_BASE_URL = ""
SMS_GATEWAY_API_KEY = ""
SMS_GATEWAY_SENDER_ID = "POSPRO"
SMS_CREDIT_PRICE = 1.5
SMS_CREDIT_CURRENCY = "MZN"


# ── Debito Pay ─────────────────────────────────────────────────────────
DEBITOPAY = {
    "BASE_URL": "https://gyqoaningqhurhvdugne.supabase.co/functions/v1",
    "API_KEY": "",  # ⚠️ ROTACIONE esta chave
    "MERCHANT_ID": "8d6ca089-0426-48ec-a239-75efe85437a7",
    "WALLET_CODE": "68376",
    "WALLET_CODES": json.loads("{}"),
    "WEBHOOK_SECRET": "",
    "TIMEOUT": 20,
    "SIGNATURE_META_KEY": "HTTP_X_WEBHOOK_SIGNATURE",
    "TIMESTAMP_META_KEY": "",
    "WEBHOOK_TOLERANCE_SECONDS": 300,
}


# ── Frontend / pagamentos ──────────────────────────────────────────────
FRONTEND_URL = "https://chanfarbilhar.osm.co.mz"
PAYMENT_RETURN_ALLOWED_ORIGINS = [FRONTEND_URL]


# ── Email ──────────────────────────────────────────────────────────────
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
EMAIL_HOST = ""
EMAIL_PORT = 587
EMAIL_HOST_USER = ""
EMAIL_HOST_PASSWORD = ""
EMAIL_USE_TLS = True
DEFAULT_FROM_EMAIL = "POS Pro <no-reply@pospro.co.mz>"


# ── Convites ───────────────────────────────────────────────────────────
INVITATION_TTL_DAYS = 7


# ── Superadmin ─────────────────────────────────────────────────────────
DJANGO_SUPERUSER_USERNAME = "admin"
DJANGO_SUPERUSER_EMAIL = "admin@exemplo.co.mz"
DJANGO_SUPERUSER_PASSWORD = "admin123"  # ⚠️ TROQUE por senha forte antes do deploy