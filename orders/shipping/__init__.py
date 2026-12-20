"""Shipping charges and labels. To add Shippo: write a class with the two methods of
`base.ShippingProvider` next to `flat_rate.py`, add it to PROVIDERS, and change
settings.SHIPPING_PROVIDER."""

from django.conf import settings
from django.utils.module_loading import import_string

PROVIDERS = {"flat_rate": "orders.shipping.flat_rate.FlatRateShipping"}


def get_shipping_provider():
    return import_string(PROVIDERS[settings.SHIPPING_PROVIDER])()
