"""Configuration checks for payments. `check --deploy` runs the deploy ones in CI."""

from django.conf import settings
from django.core.checks import Error, Tags, register


@register(Tags.security, deploy=True)
def check_stripe_keys(app_configs, **kwargs):
    return [
        Error(f"{name} is not set.", id="payments.E001")
        for name in ("STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET")
        if not getattr(settings, name)
    ]


@register(Tags.security)
def check_no_live_keys_in_debug(app_configs, **kwargs):
    if settings.DEBUG and settings.STRIPE_SECRET_KEY.startswith(("sk_live_", "rk_live_")):
        return [
            Error(
                "A live Stripe key is set while DEBUG is on. Use a test key (sk_test_) locally.",
                id="payments.E002",
            )
        ]
    return []
