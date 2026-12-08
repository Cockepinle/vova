import os
from email.utils import formataddr, parseaddr
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlparse
from django.core.exceptions import ImproperlyConfigured


BASE_DIR = Path(__file__).resolve().parent.parent

env_path = BASE_DIR / ".env"

if not os.environ.get("VERCEL") and not os.environ.get("DJANGO_SKIP_DOTENV") and env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


IS_VERCEL = bool(os.environ.get("VERCEL"))
CLOUDINARY_URL = os.environ.get("CLOUDINARY_URL", "")
LEGACY_CLOUDINARY_CLOUD_NAME = os.environ.get("LEGACY_CLOUDINARY_CLOUD_NAME", "").strip()
if LEGACY_CLOUDINARY_CLOUD_NAME and not all(
    char.isascii() and (char.isalnum() or char in "-_") for char in LEGACY_CLOUDINARY_CLOUD_NAME
):
    raise ImproperlyConfigured("Invalid LEGACY_CLOUDINARY_CLOUD_NAME.")
DEBUG = not IS_VERCEL and os.environ.get("DEBUG", "0") == "1"
database_url = os.environ.get("DATABASE_URL", "")
SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY and (not DEBUG or database_url):
    raise ImproperlyConfigured("Set SECRET_KEY when running outside local debug mode.")
SECRET_KEY = SECRET_KEY or "dev-only-pakline-secret-key"

if IS_VERCEL and not database_url:
    raise ImproperlyConfigured("Set DATABASE_URL to a persistent database when running on Vercel.")
ALLOWED_HOSTS = [host.strip() for host in os.environ.get("ALLOWED_HOSTS", "").split(",") if host.strip()]
if IS_VERCEL:
    ALLOWED_HOSTS.extend(
        host for name in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL")
        if (host := os.environ.get(name))
    )

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "store",
]

if not DEBUG and not IS_VERCEL:
    INSTALLED_APPS.insert(-1, "whitenoise.runserver_nostatic")

if CLOUDINARY_URL:
    INSTALLED_APPS.insert(-1, "cloudinary")
    INSTALLED_APPS.insert(-1, "cloudinary_storage")

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "store.access.ManagementAccessMiddleware",
    "store.cms.drafts.ManagementDraftMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
if not IS_VERCEL:
    MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "vova.urls"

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
                "store.context_processors.site_content",
            ],
        },
    },
]

WSGI_APPLICATION = "vova.wsgi.application"

if database_url:
    parsed_database_url = urlparse(database_url)
    if parsed_database_url.scheme not in {"postgres", "postgresql"}:
        raise ImproperlyConfigured("DATABASE_URL must use postgres:// or postgresql://.")
    database_options = dict(parse_qsl(parsed_database_url.query, keep_blank_values=True))
    if IS_VERCEL:
        database_options.setdefault("sslmode", "require")
        database_options.setdefault("connect_timeout", "10")

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed_database_url.path.lstrip("/")),
            "USER": unquote(parsed_database_url.username or ""),
            "PASSWORD": unquote(parsed_database_url.password or ""),
            "HOST": parsed_database_url.hostname or "",
            "PORT": parsed_database_url.port or "",
            "OPTIONS": database_options,
            "DISABLE_SERVER_SIDE_CURSORS": IS_VERCEL,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{validator}"}
    for validator in (
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    )
]

LANGUAGE_CODE = "ru-ru"

TIME_ZONE = "Europe/Moscow"

USE_I18N = True

USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = DEBUG
MEDIA_URL = os.environ.get("MEDIA_URL") or "/media/"
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT") or BASE_DIR / "media").resolve()
PERSISTENT_MEDIA_VOLUME = bool(os.environ.get("MEDIA_ROOT")) and not MEDIA_ROOT.is_relative_to(BASE_DIR)
# Leave space for multipart overhead within the Vercel request limit.
CMS_UPLOAD_MAX_BYTES = 4 * 1024 * 1024

STORAGES = {
    "default": {"BACKEND": "store.uploads.LegacyMediaFileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
if CLOUDINARY_URL:
    try:
        cloudinary_url = urlparse(CLOUDINARY_URL)
        if cloudinary_url.scheme != "cloudinary" or not all((cloudinary_url.hostname, cloudinary_url.username, cloudinary_url.password)):
            raise ValueError
    except ValueError:
        raise ImproperlyConfigured("Invalid server-side CLOUDINARY_URL.") from None

    # Both the storage backend and the SDK use credentials from the same URL.
    CLOUDINARY_STORAGE = {
        "PREFIX": "media/current/" if LEGACY_CLOUDINARY_CLOUD_NAME and cloudinary_url.hostname != LEGACY_CLOUDINARY_CLOUD_NAME else "media/",
        "CLOUD_NAME": cloudinary_url.hostname,
        "API_KEY": unquote(cloudinary_url.username),
        "API_SECRET": unquote(cloudinary_url.password),
    }
    STORAGES["default"]["BACKEND"] = "store.media_storage.StoreCloudinaryStorage"
elif IS_VERCEL or (not DEBUG and not PERSISTENT_MEDIA_VOLUME):
    STORAGES["default"]["BACKEND"] = "store.uploads.ReadOnlyMediaStorage"

SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "store.cms.content.management_csrf_failure"

ADMIN_LOGIN_MAX_ATTEMPTS = int(os.environ.get("ADMIN_LOGIN_MAX_ATTEMPTS", "5"))
ADMIN_LOGIN_WINDOW_SECONDS = int(os.environ.get("ADMIN_LOGIN_WINDOW_SECONDS", "900"))
ADMIN_LOGIN_LOCKOUT_SECONDS = int(os.environ.get("ADMIN_LOGIN_LOCKOUT_SECONDS", "900"))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_COMPANY_NAME = 'ООО "579"'
_default_from_address = parseaddr(os.environ.get("DEFAULT_FROM_EMAIL", "no-reply@pakline.ru"))[1]
_server_email_address = parseaddr(os.environ.get("SERVER_EMAIL", _default_from_address))[1]
DEFAULT_FROM_EMAIL = formataddr((EMAIL_COMPANY_NAME, _default_from_address))
SERVER_EMAIL = formataddr((EMAIL_COMPANY_NAME, _server_email_address))
MANAGER_EMAIL = os.environ.get("MANAGER_EMAIL", os.environ.get("EMAIL_HOST_USER", ""))
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT") or "587")
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "1") == "1"
EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "0") == "1"
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT") or "10")

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "0"))
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
