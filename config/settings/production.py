"""Production settings.

A required environment variable that's missing or blank stops the app from starting.
Don't loosen the security block at the end.
"""

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import ALLOWED_HOSTS, DATABASES, env
from .sentry import init_sentry

# Render can pass a variable along blank; that's as bad as not set. Add new required ones here.
REQUIRED = ["DJANGO_SECRET_KEY", "DJANGO_ADMIN_URL", "DATABASE_URL"]
if _missing := [name for name in REQUIRED if not env(name, default="").strip()]:
    raise ImproperlyConfigured(f"Set these environment variables: {', '.join(_missing)}")

DEBUG = False

# --- Database: Neon through its connection pooler (PgBouncer in transaction mode).
DATABASES["default"].update(
    # Reuse connections instead of opening one per request, and test each before reuse: Neon
    # drops them when it scales to zero, and the next request must reconnect, not fail.
    CONN_MAX_AGE=60,
    CONN_HEALTH_CHECKS=True,
    # A server-side cursor can't outlive its transaction on a transaction-mode pooler.
    DISABLE_SERVER_SIDE_CURSORS=True,
)
# Long enough for a cold start, short enough not to hang a worker if Neon is really down.
DATABASES["default"].setdefault("OPTIONS", {}).setdefault("connect_timeout", 15)

# Render sets these to the service's own *.onrender.com address, usable before the domain is.
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])
RENDER_EXTERNAL_HOSTNAME = env("RENDER_EXTERNAL_HOSTNAME", default="")
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_EXTERNAL_HOSTNAME}")

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # Served by WhiteNoise from the app, with compressed, cache-busted filenames.
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

init_sentry(env("SENTRY_DSN", default=""), release=env("RENDER_GIT_COMMIT", default=""))

# --- Security block ---
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")  # Render terminates TLS
# Start HSTS short; raise DJANGO_HSTS_SECONDS (e.g. 31536000) once HTTPS is confirmed stable.
SECURE_HSTS_SECONDS = env.int("DJANGO_HSTS_SECONDS", default=3600)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = False
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
# Order pages have a secret link in their address: never send it to another site.
SECURE_REFERRER_POLICY = "same-origin"

# HSTS preload is a deliberate later decision (it's hard to undo), so silence only that warning.
SILENCED_SYSTEM_CHECKS = ["security.W021"]
