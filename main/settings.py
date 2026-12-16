"""
Django settings for main project.
"""
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get("DJANGO_DEBUG", "False") == "True"

# True when running `manage.py test` (any test runner invocation), regardless
# of DJANGO_DEBUG. Without this, the production-hardening settings below
# (SECRET_KEY requirement, SECURE_SSL_REDIRECT) break `manage.py test` any
# time it's run the way this project actually deploys -- with DEBUG=False.
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG or TESTING:
        SECRET_KEY = "django-insecure-l(g@c4xzc9c_p^mr!-(y(@6bik2#g-9vk-o)r3_01#do@jc8#n"
    else:
        raise RuntimeError(
            "DJANGO_SECRET_KEY environment variable must be set when DJANGO_DEBUG is False."
        )

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration

SENTRY_DSN = os.environ.get("SENTRY_DSN", "")
# Kept as a dict so a test can check the installed sentry-sdk still accepts every
# option -- CI has no DSN, so init() never runs there and a bad option would only
# crash production on startup (the Storefront went down this way in Nov 2026).
SENTRY_OPTIONS = {
    "integrations": [DjangoIntegration()],
    "traces_sample_rate": 1.0,
    "send_default_pii": False,
    "environment": os.environ.get("DJANGO_ENV", "production"),
}
# Not during tests: they upload broken files on purpose, and those handled errors
# would show up in Sentry as real ones.
if SENTRY_DSN and not TESTING:
    sentry_sdk.init(dsn=SENTRY_DSN, **SENTRY_OPTIONS)

ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if h.strip()
]

CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",  # the eBay manager's API login (manage.py ebay_api_token)
    "django_htmx",
    "axes",
    "inventory",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "main.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "main.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "db"),
        "USER": os.environ.get("POSTGRES_USER", "admin"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "admin"),
        "HOST": os.environ.get("POSTGRES_HOST", "db" ),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        # Without this, Django opens a brand-new Postgres connection (full
        # TCP handshake + auth) on every single request and closes it at
        # the end -- reuse connections for up to a minute instead.
        "CONN_MAX_AGE": int(os.environ.get("DB_CONN_MAX_AGE", "60")),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/Chicago"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
# Fingerprinted static file names (app.3f2a1c.css) so every deploy gets fresh
# URLs and no browser or Cloudflare cache serves a stale stylesheet. Tests skip
# it because they don't run collectstatic, which builds the manifest.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if TESTING
            else "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"
        )
    },
}

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "mediafiles"

FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Cloudflare TLS Termination
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = not DEBUG and not TESTING
# Safe here specifically because this app is only ever reachable through the
# Cloudflare Tunnel (see docker-compose.yml) -- there's no path where a real
# visitor hits it over plain HTTP that this would break. Raised by
# `manage.py check --deploy`'s W004 if left unset.
SECURE_HSTS_SECONDS = 31536000 if (not DEBUG and not TESTING) else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG and not TESTING
SECURE_HSTS_PRELOAD = not DEBUG and not TESTING
CSRF_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_AGE = 60 * 60 * 8  # 8 hours
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

# Login brute-force protection (django-axes)
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 1  # hours
AXES_LOCKOUT_PARAMETERS = ["username", "ip_address"]
AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT = False
AXES_ENABLED = not TESTING

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "inventory:item_list"
LOGOUT_REDIRECT_URL = "login"

REST_FRAMEWORK = {
    # Browser sessions for staff, plus tokens for other Novastar sites (the eBay manager).
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework.authentication.TokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "user": "120/minute",
    },
    # Without this, GET /api/items/ serializes the entire table -- every
    # item, with its nested location and photos -- in one response. Not
    # called from this app's own templates today, but it's a live,
    # authenticated endpoint and that would only get worse as the catalog
    # grows.
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
}

# Outbound shipment-notice email. Defaults to printing to the console (log
# output) when neither EMAIL_HOST nor an explicit DJANGO_EMAIL_BACKEND is
# set, so the app runs fine with nothing configured -- but shipment emails
# won't actually reach anyone until real SMTP settings are added to .env.
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_BACKEND = os.environ.get(
    "DJANGO_EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend"
    if EMAIL_HOST
    else "django.core.mail.backends.console.EmailBackend",
)
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "True") == "True"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "inventory@novastartx.com")
# Client email recorded on orders made from eBay sales (POST /api/ebay-orders/). Nothing is
# ever emailed for those orders; the field is just required on every Order.
EBAY_ORDER_EMAIL = os.environ.get("EBAY_ORDER_EMAIL", "ebay@novastartx.com")
