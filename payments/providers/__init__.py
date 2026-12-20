"""Pick the payment provider from settings: views call `get_provider()` and never import a provider
module directly, so switching providers is a settings change."""

from django.conf import settings
from django.utils.module_loading import import_string

from .base import PaymentError, PaymentProvider

__all__ = ["PaymentError", "PaymentProvider", "get_provider"]

PROVIDERS = {"stripe": "payments.providers.stripe_provider.StripeProvider"}


def get_provider() -> PaymentProvider:
    return import_string(PROVIDERS[settings.PAYMENT_PROVIDER])()
