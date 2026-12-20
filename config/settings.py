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

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.getenv("DEBUG", "1") == "1"

SECRET_KEY = os.getenv("SECRET_KEY", "django-insecure-dev-key-troque-em-producao")
if not DEBUG and SECRET_KEY.startswith("django-insecure"):
    raise ImproperlyConfigured("Defina SECRET_KEY no ambiente quando DEBUG=0.")

# ── HOSTS ──────────────────────────────────────────────────────────────
_RENDER_HOST = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")

ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    "0.0.0.0",
    "chanfar.onrender.com",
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
    "https://chanfar.onrender.com",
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
    "corsheaders.middleware.CorsMiddleware",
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
# Connection string do Supabase (pooler, porta 6543 = transaction mode).
# A senha foi URL-encoded: '@' → '%40'.
DATABASES = {
    "default": dj_database_url.parse(
        "postgresql://postgres.ttxifequmugyrzaiwpiq:Aventureiro%402020"
        "@aws-0-eu-central-1.pooler.supabase.com:6543/postgres",
        conn_max_age=600,
        conn_health_checks=True,
    )
}
# O pooler do Supabase exige SSL.
DATABASES["default"].setdefault("OPTIONS", {})
DATABASES["default"]["OPTIONS"].setdefault("sslmode", "require")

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

CELERY_BEAT_SCHEDULE = {
    "reconcile-pending-payments": {
        "task": "billing.tasks.reconcile_pending_payments",
        "schedule": crontab(minute="*/10"),
    },
    "check-account-lifecycle-daily": {
        "task": "accounts.tasks.check_account_lifecycle",
        "schedule": crontab(hour=2, minute=0),
    },
}
ACCOUNT_REMINDER_GRACE_DAYS = int(os.getenv("ACCOUNT_REMINDER_GRACE_DAYS", "5"))

# ── Debito Pay (pagamento dos planos) ──────────────────────────────────
DEBITOPAY = {
    "BASE_URL": os.getenv("DEBITOPAY_BASE_URL", "https://gyqoaningqhurhvdugne.supabase.co/functions/v1"),
    "API_KEY": os.getenv("DEBITOPAY_API_KEY", ""),
    "MERCHANT_ID": os.getenv("DEBITOPAY_MERCHANT_ID", ""),
    "WALLET_CODE": os.getenv("DEBITOPAY_WALLET_CODE", ""),
    "WALLET_CODES": json.loads(os.getenv("DEBITOPAY_WALLET_CODES", "{}") or "{}"),
    "WEBHOOK_SECRET": os.getenv("DEBITOPAY_WEBHOOK_SECRET", ""),
    "TIMEOUT": int(os.getenv("DEBITOPAY_TIMEOUT", "20")),
    "SIGNATURE_META_KEY": os.getenv("DEBITOPAY_SIGNATURE_META_KEY", "HTTP_X_WEBHOOK_SIGNATURE"),
    "TIMESTAMP_META_KEY": os.getenv("DEBITOPAY_TIMESTAMP_META_KEY", ""),
    "WEBHOOK_TOLERANCE_SECONDS": int(os.getenv("DEBITOPAY_WEBHOOK_TOLERANCE", "300")),
}

PAYMENT_RETURN_ALLOWED_ORIGINS = list(CORS_ALLOWED_ORIGINS)

# ── Convites de funcionários ───────────────────────────────────────────
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
INVITATION_TTL_DAYS = int(os.getenv("INVITATION_TTL_DAYS", "7"))

EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "1") == "1"
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "POS Pro <no-reply@pospro.co.mz>")