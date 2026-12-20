"""Test settings. Uses DATABASE_URL if set (Postgres in CI), otherwise SQLite."""

from .dev import *  # noqa: F403

DEBUG = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
# Fixed values, whatever a local .env says.
BRAND_NAME = "Test Brand"
SITE_URL = "https://testserver"
SUPPORT_EMAIL = "hello@example.com"
# Fake, never sent anywhere; tests sign webhook payloads with the second one.
STRIPE_SECRET_KEY = "sk_test_dummy"  # noqa: S105
STRIPE_WEBHOOK_SECRET = "whsec_test_dummy"  # noqa: S105
PRINT_AGENT_TOKEN = "test-agent-token"  # noqa: S105
OWNER_EMAIL = "owner@example.com"
DEFAULT_FROM_EMAIL = "orders@mail.example.com"
