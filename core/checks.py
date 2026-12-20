"""Launch checks for the public site's protections. `check --deploy` runs them in CI."""

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register

# Cloudflare's published test keys start like this; they pass (or fail) every visitor.
TURNSTILE_TEST_KEY_PREFIXES = ("1x0000", "2x0000", "3x0000")


@register(Tags.security, deploy=True)
def check_turnstile_keys(app_configs, **kwargs):
    errors = []
    for name in ("TURNSTILE_SITE_KEY", "TURNSTILE_SECRET_KEY"):
        value = getattr(settings, name)
        if not value:
            errors.append(Error(f"{name} is not set.", id="core.E001"))
        elif value.startswith(TURNSTILE_TEST_KEY_PREFIXES):
            errors.append(
                Error(f"{name} is a Cloudflare test key; use the real one.", id="core.E002")
            )
    return errors


@register(Tags.security, deploy=True)
def check_proxy_count(app_configs, **kwargs):
    """Behind a TLS-terminating proxy, REMOTE_ADDR is the proxy for every visitor: rate limits
    and login lockouts would lump everyone together."""
    if getattr(settings, "SECURE_PROXY_SSL_HEADER", None) and not settings.TRUSTED_PROXY_COUNT:
        return [
            Error(
                "TRUSTED_PROXY_COUNT is 0 behind a proxy (SECURE_PROXY_SSL_HEADER is set).",
                hint="Set TRUSTED_PROXY_COUNT=2 on Render (its edge and its load balancer).",
                id="core.E003",
            )
        ]
    return []


@register(Tags.security, deploy=True)
def check_print_agent_token(app_configs, **kwargs):
    """It's the only thing protecting the print agent's API, so it can't be guessable."""
    if 0 < len(settings.PRINT_AGENT_TOKEN) < 32:
        return [Error("PRINT_AGENT_TOKEN needs at least 32 characters.", id="core.E005")]
    return []


@register(Tags.security, deploy=True)
def check_site_settings(app_configs, **kwargs):
    errors = []
    if not settings.SITE_URL.startswith("https://"):
        errors.append(Error("SITE_URL must be the site's https:// address.", id="core.E004"))
    if settings.BRAND_NAME == "[BRAND]":
        errors.append(Warning("BRAND_NAME isn't set; pages show [BRAND].", id="core.W001"))
    return errors
