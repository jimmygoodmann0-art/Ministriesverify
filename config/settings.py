import os
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get("DEBUG", "0") == "1"

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
VERIFY_SIGNING_KEY = os.environ["VERIFY_SIGNING_KEY"]  # separate from SECRET_KEY; NEVER change once QRs are printed
if not DEBUG and len(VERIFY_SIGNING_KEY) < 32:
    raise RuntimeError("VERIFY_SIGNING_KEY must be at least 32 characters in production.")

VERIFY_BASE_URL = os.environ.get("VERIFY_BASE_URL", "http://localhost:8000").rstrip("/")

# ---- hosts / proxy (Render terminates TLS and forwards to the container) ----
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
_render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
if _render_host:
    ALLOWED_HOSTS.append(_render_host)
_verify_host = VERIFY_BASE_URL.split("://", 1)[-1].split("/")[0]
if _verify_host and _verify_host not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(_verify_host)

CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in ALLOWED_HOSTS if h not in ("localhost", "127.0.0.1")]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
TRUSTED_PROXY_HOPS = int(os.environ.get("TRUSTED_PROXY_HOPS", "1"))  # 2 if Cloudflare sits in front of Render

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "ministries",
    "documents",
    "verify",
    "portal",
    "api",
]

MIDDLEWARE = [
    "config.middleware.ProxyRemoteAddrMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "portal.middleware.SessionLimitMiddleware",
    "portal.section.SectionMiddleware",
    "portal.middleware.TwoFactorMiddleware",
    "portal.lang.PortalLanguageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [BASE_DIR / "templates"],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "portal.section.section_context",
                "portal.context.nav",
    ]},
}]

WSGI_APPLICATION = "config.wsgi.application"

# ---- database: DATABASE_URL (Render / docker-compose) or the individual DB_* variables ----
if os.environ.get("DATABASE_URL"):
    DATABASES = {"default": dj_database_url.config(conn_max_age=600, conn_health_checks=True)}
else:
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("DB_NAME", "puntland_verify"),
        "USER": os.environ.get("DB_USER", "postgres"),
        "PASSWORD": os.environ.get("DB_PASSWORD", ""),
        "HOST": os.environ.get("DB_HOST", "localhost"),
        "PORT": os.environ.get("DB_PORT", "5432"),
    }}

# Shared rate-limit counters across gunicorn workers (table made by `createcachetable`)
CACHES = {"default": {
    "BACKEND": "django.core.cache.backends.db.DatabaseCache",
    "LOCATION": "django_cache_table",
}}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en"
TIME_ZONE = "Africa/Mogadishu"
USE_TZ = True

# ---- static (WhiteNoise) and media (persistent disk) ----
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# FILE_STORAGE=database keeps photos/logos/PDFs in PostgreSQL (for hosts with no persistent disk, e.g. Render free).
_default_storage = ("documents.storage.DatabaseStorage" if os.environ.get("FILE_STORAGE") == "database"
                    else "django.core.files.storage.FileSystemStorage")
STORAGES = {
    "default": {"BACKEND": _default_storage},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT", BASE_DIR / "media"))

# Who must use an authenticator app: off | superuser | all (anyone who enrols must always use it)
REQUIRE_2FA = os.environ.get("REQUIRE_2FA", "superuser")

LOGIN_URL = "portal:login"
LOGIN_REDIRECT_URL = "portal:dashboard"
LOGOUT_REDIRECT_URL = "portal:login"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
DATA_UPLOAD_MAX_MEMORY_SIZE = 8 * 1024 * 1024  # API photo_base64 bodies

if not DEBUG:
    SECURE_SSL_REDIRECT = True
    SECURE_REDIRECT_EXEMPT = [r"^healthz$"]
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_CONTENT_TYPE_NOSNIFF = True

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
}


# ---- e-mail (optional; used only for the daily alert summary). Without EMAIL_HOST nothing is sent. ----
if os.environ.get("EMAIL_HOST"):
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = os.environ["EMAIL_HOST"]
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "1") == "1"
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "verification@localhost")


# ---- sessions: sign staff out after a period of inactivity and after a maximum total time ----
SESSION_IDLE_MINUTES = max(5, int(os.environ.get("SESSION_IDLE_MINUTES", "30")))
SESSION_MAX_HOURS = max(1, int(os.environ.get("SESSION_MAX_HOURS", "12")))
SESSION_COOKIE_AGE = SESSION_IDLE_MINUTES * 60      # idle limit: renewed on every request
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
