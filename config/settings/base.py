"""Settings shared by every environment.

Values that differ per environment or are secret come from environment variables (listed in
`.env.example`, explained in docs/LAUNCH_GUIDE.md). `dev.py` supplies safe local defaults;
`production.py` requires the important ones.
"""

from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

# The store's name, everywhere: pages, emails, Stripe's checkout, the admin header.
BRAND_NAME = env("BRAND_NAME", default="") or "[BRAND]"

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])


def _normalize_admin_url(value: str) -> str:
    path = value.strip("/") + "/"
    if path in ("/", "admin/"):
        raise ImproperlyConfigured("DJANGO_ADMIN_URL must be set to a non-default path.")
    return path


# Staff pages (Django's admin and the production dashboard) live under this path.
ADMIN_URL = _normalize_admin_url(env("DJANGO_ADMIN_URL"))

INSTALLED_APPS = [
    # django.contrib.admin, with the two-factor site (core/admin_site.py) as `admin.site`.
    "core.admin_config.SecureAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.forms",  # for FORM_RENDERER
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "axes",
    "anymail",
    "csp",
    "core",
    "notifications",
    "uploads",
    "catalog",
    "orders",
    "payments",
    "figurines",
    "favors",
    "production",
]

MIDDLEWARE = [
    # First: answers Render's health check before host checks or the HTTPS redirect.
    "core.middleware.HealthCheckMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "core.middleware.NoIndexMiddleware",  # before WhiteNoise, so static files get it too
    # GET/HEAD on any host but SITE_URL's goes there (301).
    "core.middleware.CanonicalHostMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "csp.middleware.CSPMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "core.middleware.AdminIdleTimeoutMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Last, per django-axes: turns a locked-out login into the lockout page.
    "axes.middleware.AxesMiddleware",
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
                "core.context_processors.site",
                "orders.context_processors.cart",
            ],
        },
    },
]

# Form widgets can use this project's templates (templates/uploads/widget.html).
FORM_RENDERER = "django.forms.renderers.TemplatesSetting"

WSGI_APPLICATION = "config.wsgi.application"

# No ATOMIC_REQUESTS: code that needs a transaction opens its own, so no lock is held while
# calling Stripe, R2 or the email provider.
DATABASES = {"default": env.db("DATABASE_URL")}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Two weeks, so a cart survives until the customer comes back. Staff pages have their own,
# much shorter, idle timeout.
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
SESSION_COOKIE_HTTPONLY = True
ADMIN_IDLE_TIMEOUT_MINUTES = env.int("ADMIN_IDLE_TIMEOUT_MINUTES", default=60)

# --- Staff login: password and authenticator code (core/admin_site.py), with a django-axes lockout
# after repeated failures.
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",  # must be first: refuses locked-out logins
    "django.contrib.auth.backends.ModelBackend",
]


def _totp_issuer(device) -> str:
    """The account's label in the authenticator app."""
    from django.conf import settings

    return f"{settings.BRAND_NAME} staff"


OTP_TOTP_ISSUER = _totp_issuer
# Never show a device's secret (key or QR code) on django-otp's own admin pages.
OTP_ADMIN_HIDE_SENSITIVE_DATA = True
# 5 failures for one username from one IP lock that pair for an hour. Locking by username alone
# would let anyone lock the owner out of their own admin.
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = 1  # hours
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True
AXES_CLIENT_IP_CALLABLE = "core.http.axes_client_ip"
AXES_LOCKOUT_TEMPLATE = "admin/locked_out.html"
AXES_DISABLE_ACCESS_LOG = True  # store failures only, not every successful login

# Reverse proxies in front of the app (2 on Render: its edge and its load balancer). Used to read
# the visitor's IP for rate limits and lockouts; 0 means use REMOTE_ADDR directly.
TRUSTED_PROXY_COUNT = env.int("TRUSTED_PROXY_COUNT", default=0)

LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/New_York"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

# --- Files. Development and tests keep them in ./media; production.py moves both stores to R2.
# "default" is public (product photos and 3D previews), "private" is everything from customers.
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
LOCAL_UPLOADS = False  # dev.py turns on the pages that stand in for R2
STORAGES = {
    "default": {
        "BACKEND": "uploads.storage.LocalStorage",
        "OPTIONS": {"alias": "default", "location": MEDIA_ROOT / "public"},
    },
    "private": {
        "BACKEND": "uploads.storage.LocalStorage",
        "OPTIONS": {"alias": "private", "location": MEDIA_ROOT / "private"},
    },
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# Public origin, e.g. https://example.com. Used where there's no request to build absolute links
# from: Stripe's return URLs and links in emails. Until the domain is connected it's Render's
# own address, which Render provides.
SITE_URL = (env("SITE_URL", default="") or env("RENDER_EXTERNAL_URL", default="")).rstrip("/")

# Pre-launch: until this is on, robots.txt turns crawlers away and every page says noindex.
SITE_INDEXABLE = env.bool("SITE_INDEXABLE", default=False)

# --- Email (notifications/emails.py): Resend or Postmark through django-anymail. Switching
# provider is only these two variables; nothing else in the code knows which one is used.
EMAIL_PROVIDER = env("EMAIL_PROVIDER", default="")
_ANYMAIL_PROVIDERS = {
    "resend": ("anymail.backends.resend.EmailBackend", "RESEND_API_KEY"),
    "postmark": ("anymail.backends.postmark.EmailBackend", "POSTMARK_SERVER_TOKEN"),
}
if EMAIL_PROVIDER:
    if EMAIL_PROVIDER not in _ANYMAIL_PROVIDERS:
        raise ImproperlyConfigured(
            f"EMAIL_PROVIDER must be one of: {', '.join(_ANYMAIL_PROVIDERS)}."
        )
    EMAIL_BACKEND, _api_key_setting = _ANYMAIL_PROVIDERS[EMAIL_PROVIDER]
    ANYMAIL = {
        _api_key_setting: env("EMAIL_API_KEY", default=""),
        "REQUESTS_TIMEOUT": 10,  # seconds; a customer may be waiting on this request
    }
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="") or "orders@localhost"
# Shown in the footer and used as the reply-to address of every email.
SUPPORT_EMAIL = env("SUPPORT_EMAIL", default="")
# Where the site tells the owner about orders, quote requests and problems.
OWNER_EMAIL = env("OWNER_EMAIL", default="")

# --- Cloudflare Web Analytics. Blank = off: no script on any page.
CLOUDFLARE_ANALYTICS_TOKEN = env("CLOUDFLARE_ANALYTICS_TOKEN", default="").strip()
_ANALYTICS_SCRIPT = ["https://static.cloudflareinsights.com"] if CLOUDFLARE_ANALYTICS_TOKEN else []
_ANALYTICS_REPORT = ["https://cloudflareinsights.com"] if CLOUDFLARE_ANALYTICS_TOKEN else []

# --- Content Security Policy. No 'unsafe-inline': templates have no inline scripts or styles.
TURNSTILE_ORIGIN = "https://challenges.cloudflare.com"
CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": ["'self'"],
        "script-src": ["'self'", TURNSTILE_ORIGIN, *_ANALYTICS_SCRIPT],
        "frame-src": [TURNSTILE_ORIGIN],
        "style-src": ["'self'"],
        "img-src": ["'self'", "data:"],
        "font-src": ["'self'"],
        "connect-src": ["'self'", *_ANALYTICS_REPORT],
        # The pay button's form redirects to Stripe; browsers apply form-action to that too.
        "form-action": ["'self'", "https://checkout.stripe.com"],
        "frame-ancestors": ["'none'"],
        "base-uri": ["'self'"],
        "object-src": ["'none'"],
    }
}

# --- Shipping and tax: which implementation the store uses (orders/shipping/, orders/tax.py).
SHIPPING_PROVIDER = "flat_rate"
TAX_CALCULATOR = "state_rates"
# Who turns a customer's photos into a 3D model (figurines/modeling/).
MODEL_PROVIDER = "manual"
# Shared with the print agent on the workshop PC (production/api.py). Blank = its API is off.
PRINT_AGENT_TOKEN = env("PRINT_AGENT_TOKEN", default="")

# --- Payments: Stripe Checkout. Test keys in development; live keys only in production. ---
PAYMENT_PROVIDER = "stripe"
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", default="")
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", default="")

# --- Spam check on public forms: Cloudflare Turnstile. Dev and tests default to Cloudflare's
# published test keys, which always pass; production must set real ones (deploy check).
TURNSTILE_SITE_KEY = env("TURNSTILE_SITE_KEY", default="")
TURNSTILE_SECRET_KEY = env("TURNSTILE_SECRET_KEY", default="")

# Never log secrets, customer details or order links.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"axes": {"level": "WARNING"}},
}
