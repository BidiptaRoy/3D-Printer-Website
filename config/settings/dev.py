"""Local development settings. Runs with no `.env` file (SQLite, insecure dev key)."""

import os
from pathlib import Path

import environ

# Load .env first: read_env never overwrites a variable that is already set, so the defaults
# below must come after it or they would silently win over .env values.
environ.Env.read_env(Path(__file__).resolve().parent.parent.parent / ".env")

DEV_DEFAULTS = {
    "DJANGO_SECRET_KEY": "dev-insecure-key-do-not-use-in-production",
    "DATABASE_URL": "sqlite:///db.sqlite3",
    "DJANGO_ADMIN_URL": "staff-dev/",
    "DJANGO_ALLOWED_HOSTS": "localhost,127.0.0.1",
    "SITE_URL": "http://127.0.0.1:8000",
    # Cloudflare's published Turnstile test keys: the widget always passes.
    "TURNSTILE_SITE_KEY": "1x00000000000000000000AA",
    "TURNSTILE_SECRET_KEY": "1x0000000000000000000000000000000AA",
}
# Fill in unset *or blank* values: a .env copied from .env.example has `NAME=` lines, which
# read_env loads as empty strings that setdefault would leave in place.
for name, value in DEV_DEFAULTS.items():
    if not os.environ.get(name):
        os.environ[name] = value

from .base import *  # noqa: E402, F403

DEBUG = True
# WhiteNoise rescans on each request, so dev and tests need no collectstatic (dev only).
WHITENOISE_AUTOREFRESH = True
LOCAL_UPLOADS = True

# Emails print to the runserver console, unless EMAIL_PROVIDER is set in .env to try a real one.
if not EMAIL_PROVIDER:  # noqa: F405
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
    OWNER_EMAIL = OWNER_EMAIL or "owner@example.com"  # noqa: F405
