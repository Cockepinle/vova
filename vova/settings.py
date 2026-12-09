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
        key = key.strip()
        if key.startswith("TIMEWEB_EMAIL_"):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        os.environ.setdefault(key, value)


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

_selected_email_provider = os.environ.get("EMAIL_PROVIDER", "").strip().lower()
if not _selected_email_provider and any(key.startswith("TIMEWEB_EMAIL_") for key in os.environ):
    raise ImproperlyConfigured("Set EMAIL_PROVIDER explicitly when TIMEWEB_EMAIL_* variables are present.")
EMAIL_PROVIDER = _selected_email_provider or "legacy"
EMAIL_COMPANY_NAME = 'ООО "579"'
TIMEWEB_EMAIL_ADDRESS = "info@ooo579.ru"
MAIL_TRUSTED_PROXY_IPS = frozenset(
    address.strip() for address in os.environ.get("MAIL_TRUSTED_PROXY_IPS", "").split(",") if address.strip()
)

if EMAIL_PROVIDER == "timeweb":
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    _timeweb_keys = (
        "HOST", "PORT", "USE_SSL", "USE_TLS", "HOST_USER", "HOST_PASSWORD",
        "DEFAULT_FROM_EMAIL", "MANAGER_EMAIL", "TIMEOUT",
    )
    _missing_timeweb_keys = [f"TIMEWEB_EMAIL_{key}" for key in _timeweb_keys
                             if not os.environ.get(f"TIMEWEB_EMAIL_{key}", "").strip()]
    if _missing_timeweb_keys:
        raise ImproperlyConfigured("Set " + ", ".join(_missing_timeweb_keys) + " before activating Timeweb.")

    EMAIL_HOST = os.environ["TIMEWEB_EMAIL_HOST"].strip()
    try:
        EMAIL_PORT = int(os.environ["TIMEWEB_EMAIL_PORT"])
        EMAIL_TIMEOUT = int(os.environ["TIMEWEB_EMAIL_TIMEOUT"])
    except ValueError:
        raise ImproperlyConfigured("Timeweb SMTP port and timeout must be integers.") from None
    if EMAIL_HOST.casefold() != "smtp.timeweb.ru" or EMAIL_PORT != 465:
        raise ImproperlyConfigured("Timeweb SMTP requires smtp.timeweb.ru on port 465.")
    if EMAIL_TIMEOUT <= 0:
        raise ImproperlyConfigured("TIMEWEB_EMAIL_TIMEOUT must be positive.")
    EMAIL_USE_SSL = os.environ["TIMEWEB_EMAIL_USE_SSL"].strip().lower() in {"1", "true"}
    EMAIL_USE_TLS = os.environ["TIMEWEB_EMAIL_USE_TLS"].strip().lower() in {"1", "true"}
    if not EMAIL_USE_SSL or os.environ["TIMEWEB_EMAIL_USE_TLS"].strip().lower() not in {"0", "false"}:
        raise ImproperlyConfigured("Timeweb requires implicit TLS: set USE_SSL=True and USE_TLS=False.")

    _timeweb_mailboxes = {
        key: os.environ[f"TIMEWEB_EMAIL_{key}"].strip().casefold()
        for key in ("HOST_USER", "DEFAULT_FROM_EMAIL", "MANAGER_EMAIL")
    }
    _invalid_timeweb_mailboxes = [
        f"TIMEWEB_EMAIL_{key}" for key, address in _timeweb_mailboxes.items()
        if address != TIMEWEB_EMAIL_ADDRESS
    ]
    if _invalid_timeweb_mailboxes:
        raise ImproperlyConfigured(
            ", ".join(_invalid_timeweb_mailboxes) + " must use the corporate mailbox info@ooo579.ru."
        )
    EMAIL_HOST_USER = _timeweb_mailboxes["HOST_USER"]
    MANAGER_EMAIL = _timeweb_mailboxes["MANAGER_EMAIL"]
    EMAIL_HOST_PASSWORD = os.environ["TIMEWEB_EMAIL_HOST_PASSWORD"]
    DEFAULT_FROM_EMAIL = SERVER_EMAIL = formataddr((EMAIL_COMPANY_NAME, _timeweb_mailboxes["DEFAULT_FROM_EMAIL"]))
elif EMAIL_PROVIDER == "legacy":
    EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
    EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT") or "587")
    EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT") or "10")
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "1") == "1"
    EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "0") == "1"
    MANAGER_EMAIL = os.environ.get("MANAGER_EMAIL", EMAIL_HOST_USER)
    _default_from_address = parseaddr(os.environ.get("DEFAULT_FROM_EMAIL", "no-reply@pakline.ru"))[1]
    _server_email_address = parseaddr(os.environ.get("SERVER_EMAIL", _default_from_address))[1]
    DEFAULT_FROM_EMAIL = formataddr((EMAIL_COMPANY_NAME, _default_from_address))
    SERVER_EMAIL = formataddr((EMAIL_COMPANY_NAME, _server_email_address))
else:
    raise ImproperlyConfigured("EMAIL_PROVIDER must be legacy or timeweb.")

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
