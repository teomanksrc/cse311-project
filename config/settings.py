"""Django settings for the PO score management system.

All environment-specific values come from environment variables (see .env.example).
"""

import os
import socket
import sys
import warnings
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DEV_SECRET_KEY = "django-insecure-dev-only-change-me"


def check_secret_key(key, debug):
    """Production (DEBUG=False) refuses a missing, default or weak key; the rule is Django's own deploy check."""
    if debug:
        return key
    if not key or key.startswith("django-insecure-") or len(key) < 50 or len(set(key)) < 5:
        raise ImproperlyConfigured(
            "DJANGO_DEBUG=False needs a strong DJANGO_SECRET_KEY (at least 50 random characters). Generate one with: "
            'python -c "import secrets; print(secrets.token_urlsafe(50))"'
        )
    return key


DEBUG = env_bool("DJANGO_DEBUG", True)
# "or": a blank line such as DJANGO_SECRET_KEY= in .env counts as not set.
SECRET_KEY = check_secret_key(os.environ.get("DJANGO_SECRET_KEY") or DEV_SECRET_KEY, DEBUG)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
# Only needed for origins other than the site's own host (e.g. a custom domain): "https://example.org,..."
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

# Behind a platform that terminates HTTPS (Render): trust its X-Forwarded-Proto header so Django knows the
# request was HTTPS (otherwise login POSTs fail the CSRF origin check), and only send cookies over HTTPS.
# Off by default: without such a proxy in front, a client could fake the header.
if env_bool("DJANGO_SECURE_PROXY", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 3600  # short on purpose: the domain is the platform's, not ours

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts",
    "curriculum",
    "grading",
    "scoring",
    "reporting",
    "alerts",
]

AUTH_USER_MODEL = "accounts.User"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves static files under gunicorn (DEBUG=False)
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
        "DIRS": [BASE_DIR / "templates"],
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


# Database: PostgreSQL by default.
# USE_SQLITE=True forces SQLite. Otherwise we probe the Postgres port. If nothing is listening
# (e.g. Docker is not running), development (DEBUG=True) falls back to SQLite with a warning,
# but production (DEBUG=False) stops: writing real data into a local SQLite file would be silent data loss.
def postgres_reachable(host, port, timeout=1.0):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def use_postgres(use_sqlite, debug, reachable, where):
    """True for PostgreSQL, False for SQLite. Raises when production cannot reach PostgreSQL."""
    if use_sqlite:
        return False
    if reachable():
        return True
    if debug:
        warnings.warn(f"PostgreSQL not reachable at {where}; falling back to SQLite.", stacklevel=2)
        return False
    raise ImproperlyConfigured(
        f"PostgreSQL not reachable at {where} and DJANGO_DEBUG=False, so the app will not fall back to SQLite. "
        "Start PostgreSQL (or fix POSTGRES_HOST/POSTGRES_PORT), or set USE_SQLITE=True on purpose."
    )


DB_HOST = os.environ.get("POSTGRES_HOST", "localhost")
DB_PORT = int(os.environ.get("POSTGRES_PORT") or "5432")

USE_POSTGRES = use_postgres(
    use_sqlite=env_bool("USE_SQLITE", False),
    debug=DEBUG,
    reachable=lambda: postgres_reachable(DB_HOST, DB_PORT),
    where=f"{DB_HOST}:{DB_PORT}",
)

if USE_POSTGRES:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("POSTGRES_DB", "po_system"),
            "USER": os.environ.get("POSTGRES_USER", "po_user"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "po_password"),
            "HOST": DB_HOST,
            "PORT": DB_PORT,
            # Hosted databases (Neon) need POSTGRES_SSLMODE=require; empty keeps the libpq default.
            "OPTIONS": {"sslmode": os.environ["POSTGRES_SSLMODE"]} if os.environ.get("POSTGRES_SSLMODE") else {},
        }
    }
    # Optional read replica (docker compose --profile replica, see docs/scalability.md). Read-only pages
    # ask config.replica.read_db() which database to use. The test suite always runs on one database.
    REPLICA_HOST = os.environ.get("POSTGRES_REPLICA_HOST", "").strip()
    if REPLICA_HOST and sys.argv[1:2] != ["test"]:
        DATABASES["replica"] = {
            **DATABASES["default"],
            "HOST": REPLICA_HOST,
            "PORT": int(os.environ.get("POSTGRES_REPLICA_PORT") or "5433"),  # the port docker-compose.yml publishes
            "OPTIONS": {**DATABASES["default"]["OPTIONS"], "connect_timeout": 2},
        }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Europe/Istanbul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"  # target of collectstatic

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Optional AI features (report commentary, syllabus parsing). Empty key = AI switched off.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest").strip()

# Password that seed_demo gives the "admin" login. Empty: the shared demo password (1234), which only
# development allows; with DJANGO_DEBUG=False seed_demo refuses, so a public site never has a known admin password.
DEMO_ADMIN_PASSWORD = os.environ.get("DEMO_ADMIN_PASSWORD", "").strip()
DEMO_ADMIN_PASSWORD_REQUIRED = not DEBUG

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "accounts:login"

# E-mail: the console backend prints messages in the terminal, so development needs no setup.
# For real SMTP set EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend and the variables below.
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT") or "25")
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", False)
EMAIL_TIMEOUT = 10  # seconds; a mail server that hangs must not block the page
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "po-system@example.com")
