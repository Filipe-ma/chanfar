"""
Settings do backend (Django REST Framework, consumido pelo Next.js).
"""
import json
import os
import sys
from datetime import timedelta
from pathlib import Path
import dj_database_url
from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DEBUG = os.getenv("DEBUG", "1") == "1"

# SEGURANÇA: em produção (DEBUG=0) a SECRET_KEY é obrigatória no ambiente;
# o valor "inseguro" abaixo só existe para desenvolvimento local.
SECRET_KEY = os.getenv("SECRET_KEY", "django-insecure-dev-key-troque-em-producao")
if not DEBUG and SECRET_KEY.startswith("django-insecure"):
    raise ImproperlyConfigured("Defina SECRET_KEY no ambiente quando DEBUG=0.")

# ── HOSTS ──────────────────────────────────────────────────────────────
_RENDER_HOST = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")

ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    "0.0.0.0",
    "i-sgb-backend-1.onrender.com",
    "i-sgb-backend.onrender.com",
    "pos.osm.co.mz",
    "app.pos.osm.co.mz",
    "isge.co.za",
    "www.isge.co.za",
    ".vercel.app",
]
if _RENDER_HOST:
    ALLOWED_HOSTS.append(_RENDER_HOST)

if DEBUG:
    ALLOWED_HOSTS = ["*"]

CSRF_TRUSTED_ORIGINS = [
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "https://i-sgb-backend.onrender.com",
    "https://i-sgb-backend-1.onrender.com",
    "https://pos.osm.co.mz",
    "https://app.pos.osm.co.mz",
    "https://isge.co.za",
    "https://www.isge.co.za",
    "https://*.vercel.app",
]
if _RENDER_HOST:
    CSRF_TRUSTED_ORIGINS.append(f"https://{_RENDER_HOST}")


INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    "rest_framework",
    "rest_framework_simplejwt",
    "corsheaders",
    "django_celery_results",
    "drf_spectacular",

    "accounts.apps.AccountsConfig",   # ← garante o ready() e o carregamento dos signals
    "inventory",
    "sales",
    "billing",
    "notifications",
]

# ⚠️ ORDEM CORRETA (documentação oficial do django-cors-headers):
#   1. SecurityMiddleware
#   2. SessionMiddleware
#   3. CorsMiddleware  ← AQUI (depois de Session, antes de Common)
#   4. CommonMiddleware
#   5. CsrfViewMiddleware
#   6. AuthenticationMiddleware
#   7. MessageMiddleware
#   8. XFrameOptionsMiddleware
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",           # ← MOVIDO PARA AQUI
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
# Ordem de escolha (NENHUMA credencial fica escrita no código):
#   1. DATABASE_URL  (ex.: a connection string do Supabase/Render, no .env)
#   2. POSTGRES_DB + POSTGRES_USER + ... (Docker/Postgres)
#   3. SQLite local (desenvolvimento e testes)
if os.getenv("DATABASE_URL"):
    DATABASES = {
        "default": dj_database_url.parse(
            os.environ["DATABASE_URL"], conn_max_age=600, conn_health_checks=True
        )
    }
elif os.getenv("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["POSTGRES_DB"],
            "USER": os.getenv("POSTGRES_USER", ""),
            "PASSWORD": os.getenv("POSTGRES_PASSWORD", ""),
            "HOST": os.getenv("POSTGRES_HOST", "localhost"),
            "PORT": os.getenv("POSTGRES_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "pt"
LANGUAGES = [("pt", "Português"), ("en", "English")]
TIME_ZONE = os.getenv("TIME_ZONE", "Africa/Maputo")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ── CORS / Next.js ─────────────────────────────────────────────────────
CORS_ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "https://isge.co.za",
    "https://www.isge.co.za",
    "https://pos.osm.co.mz",
    "https://app.pos.osm.co.mz",
    "https://i-sgb-backend.onrender.com",
    "https://i-sgb-backend-1.onrender.com",
]

_extra_cors = os.getenv("CORS_ALLOWED_ORIGINS", "")
if _extra_cors:
    CORS_ALLOWED_ORIGINS.extend(
        [o.strip() for o in _extra_cors.split(",") if o.strip()]
    )

CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https://i-sgb-.*\.vercel\.app$",
    r"^https://.*\.vercel\.app$",
]

CORS_ALLOW_CREDENTIALS = True

CORS_ALLOW_HEADERS = [
    "accept",
    "accept-encoding",
    "authorization",
    "content-type",
    "dnt",
    "origin",
    "user-agent",
    "x-csrftoken",
    "x-requested-with",
]

CORS_ALLOW_METHODS = [
    "DELETE",
    "GET",
    "OPTIONS",
    "PATCH",
    "POST",
    "PUT",
]

# ── CSRF ───────────────────────────────────────────────────────────────
CSRF_COOKIE_SAMESITE = "None"
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_SAMESITE = "None"
SESSION_COOKIE_SECURE = True

# ── Django REST Framework + JWT ────────────────────────────────────────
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
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "POS Pro API",
    "DESCRIPTION": "API do backend multiempresa (Django) consumida pelo frontend Next.js.",
    "VERSION": "1.0.0",
}

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# ── Celery / Redis ─────────────────────────────────────────────────────
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = "django-db"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_ALWAYS_EAGER = os.getenv("CELERY_TASK_ALWAYS_EAGER", "1") == "1"
# Ao rodar `manage.py test`, as tasks (SMS...) executam na hora, sem Redis.
if "test" in sys.argv:
    CELERY_TASK_ALWAYS_EAGER = True

# ── SMS ────────────────────────────────────────────────────────────────
SMS_PROVIDER = os.getenv("SMS_PROVIDER", "mock")
SMS_GATEWAY_BASE_URL = os.getenv("SMS_GATEWAY_BASE_URL", "")
SMS_GATEWAY_API_KEY = os.getenv("SMS_GATEWAY_API_KEY", "")
SMS_GATEWAY_SENDER_ID = os.getenv("SMS_GATEWAY_SENDER_ID", "POSPRO")

# ── Billing: créditos de SMS ───────────────────────────────────────────
SMS_CREDIT_PRICE = os.getenv("SMS_CREDIT_PRICE", "1.5")
SMS_CREDIT_CURRENCY = os.getenv("SMS_CREDIT_CURRENCY", "MZN")

# Cron diário do ciclo de vida da conta (D+30 lembrete, D+35 suspensão).
# Executado pelo processo `celery -A config beat` (ver docker-compose.yml).
CELERY_BEAT_SCHEDULE = {
    # Reconciliação: pagamentos ainda "pendentes" são conferidos no Debito Pay
    # (action=check-status), para o caso de um webhook se perder.
    "reconcile-pending-payments": {
        "task": "billing.tasks.reconcile_pending_payments",
        "schedule": crontab(minute="*/10"),
    },
    "check-account-lifecycle-daily": {
        "task": "accounts.tasks.check_account_lifecycle",
        "schedule": crontab(hour=2, minute=0),  # 02:00, fuso TIME_ZONE (Africa/Maputo)
    },
}
# Dias entre o lembrete e a suspensão (D+30 -> D+35 = 5 dias).
ACCOUNT_REMINDER_GRACE_DAYS = int(os.getenv("ACCOUNT_REMINDER_GRACE_DAYS", "5"))

# ── Debito Pay (pagamento dos planos) ──────────────────────────────────
# Todas as credenciais vêm do ambiente (.env, que NÃO vai para o git).
DEBITOPAY = {
    "BASE_URL": os.getenv("DEBITOPAY_BASE_URL", "https://gyqoaningqhurhvdugne.supabase.co/functions/v1"),
    "API_KEY": os.getenv("DEBITOPAY_API_KEY", ""),
    "MERCHANT_ID": os.getenv("DEBITOPAY_MERCHANT_ID", ""),
    "WALLET_CODE": os.getenv("DEBITOPAY_WALLET_CODE", ""),
    # Carteiras por método, se forem diferentes (a documentação mostra que cada
    # carteira tem um `payment_method` e uma moeda). Ex.:
    #   DEBITOPAY_WALLET_CODES={"mpesa":"12345","payfast":"67890"}
    # Métodos sem entrada usam WALLET_CODE.
    "WALLET_CODES": json.loads(os.getenv("DEBITOPAY_WALLET_CODES", "{}") or "{}"),
    "WEBHOOK_SECRET": os.getenv("DEBITOPAY_WEBHOOK_SECRET", ""),
    "TIMEOUT": int(os.getenv("DEBITOPAY_TIMEOUT", "20")),
    # Documentação oficial: assinatura HMAC-SHA256 (hex) do corpo bruto, no header
    # `x-webhook-signature` (no formato META do Django: HTTP_X_WEBHOOK_SIGNATURE).
    "SIGNATURE_META_KEY": os.getenv("DEBITOPAY_SIGNATURE_META_KEY", "HTTP_X_WEBHOOK_SIGNATURE"),
    # A documentação não usa header de timestamp (o timestamp vai no corpo). Deixe
    # vazio; só preencha se o Debito Pay passar a enviar um header de timestamp.
    "TIMESTAMP_META_KEY": os.getenv("DEBITOPAY_TIMESTAMP_META_KEY", ""),
    "WEBHOOK_TOLERANCE_SECONDS": int(os.getenv("DEBITOPAY_WEBHOOK_TOLERANCE", "300")),
}

# Origens permitidas no return_url (Visa/Mastercard/PayFast) — evita open-redirect.
PAYMENT_RETURN_ALLOWED_ORIGINS = list(CORS_ALLOWED_ORIGINS)


# ── Convites de funcionários ───────────────────────────────────────────
# Base dos links enviados por SMS/email (página /invite/<token> do frontend).
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
INVITATION_TTL_DAYS = int(os.getenv("INVITATION_TTL_DAYS", "7"))

# Email: sem configuração, os emails aparecem na consola (desenvolvimento).
# Em produção defina EMAIL_HOST, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, ...
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "1") == "1"
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "POS Pro <no-reply@pospro.co.mz>")