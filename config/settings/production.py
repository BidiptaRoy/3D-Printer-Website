"""Production settings.

A required environment variable that's missing or blank stops the app from starting.
Don't loosen the security block at the end.
"""

from urllib.parse import urlsplit

from botocore.config import Config
from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import ALLOWED_HOSTS, CONTENT_SECURITY_POLICY, DATABASES, env
from .sentry import init_sentry

# Render can pass a variable along blank; that's as bad as not set. Add new required ones here.
REQUIRED = [
    "DJANGO_SECRET_KEY",
    "DJANGO_ADMIN_URL",
    "DATABASE_URL",
    "R2_ENDPOINT_URL",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_PUBLIC_BUCKET",
    "R2_PRIVATE_BUCKET",
    "R2_PUBLIC_DOMAIN",
]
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

# --- Files on Cloudflare R2 (S3-compatible). Product media is public through R2_PUBLIC_DOMAIN;
# customer photos and model files sit in a private bucket, reachable only by short-lived links.
_endpoint = urlsplit(env("R2_ENDPOINT_URL"))
if _endpoint.scheme != "https" or not _endpoint.netloc or _endpoint.path.strip("/"):
    raise ImproperlyConfigured(
        "R2_ENDPOINT_URL must be https://<account id>.r2.cloudflarestorage.com, "
        "without the bucket name."
    )
_endpoint_origin = f"https://{_endpoint.netloc}"
_public_domain = env("R2_PUBLIC_DOMAIN")
if "/" in _public_domain or ":" in _public_domain:
    raise ImproperlyConfigured(
        "R2_PUBLIC_DOMAIN must be a bare host name like media.example.com (no https://, no slash)."
    )
_R2 = {
    "endpoint_url": _endpoint_origin,
    "access_key": env("R2_ACCESS_KEY_ID"),
    "secret_key": env("R2_SECRET_ACCESS_KEY"),
    "region_name": "auto",
    # django-storages uses this Config as given (its own signature options are then ignored).
    "client_config": Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},  # one host for both buckets, named in the policy below
        # Checksums only where an operation requires them: R2 hasn't always accepted the newer
        # default checksum headers that boto3 sends, and a browser wouldn't send them.
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
    ),
}
STORAGES = {
    "default": {
        "BACKEND": "uploads.storage.R2Storage",
        "OPTIONS": {
            **_R2,
            "bucket_name": env("R2_PUBLIC_BUCKET"),
            "custom_domain": _public_domain,
            "querystring_auth": False,
            # Names are random and never reused, so a file can be cached for a year.
            "object_parameters": {"CacheControl": "public, max-age=31536000, immutable"},
        },
    },
    "private": {
        "BACKEND": "uploads.storage.R2Storage",
        "OPTIONS": {
            **_R2,
            "bucket_name": env("R2_PRIVATE_BUCKET"),
            "querystring_auth": True,
            "querystring_expire": 300,  # seconds a link to a private file works
        },
    },
    # Served by WhiteNoise from the app, with compressed, cache-busted filenames.
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# Pages show files from both buckets, and browsers upload to (and fetch 3D models from) R2.
for _directive in ("img-src", "connect-src"):
    CONTENT_SECURITY_POLICY["DIRECTIVES"][_directive] += [
        f"https://{_public_domain}",
        _endpoint_origin,
    ]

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
