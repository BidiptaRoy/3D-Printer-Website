"""Carriers and their public tracking pages."""

from urllib.parse import quote

from django.db import models


class Carrier(models.TextChoices):
    USPS = "usps", "USPS"
    UPS = "ups", "UPS"
    FEDEX = "fedex", "FedEx"


_TRACKING_PAGES = {
    Carrier.USPS: "https://tools.usps.com/go/TrackConfirmAction?tLabels=",
    Carrier.UPS: "https://www.ups.com/track?tracknum=",
    Carrier.FEDEX: "https://www.fedex.com/fedextrack/?trknbr=",
}


def tracking_url(carrier: str, number: str) -> str:
    """ "" until there's a number to track."""
    page = _TRACKING_PAGES.get(carrier)
    return page + quote(number, safe="") if page and number else ""
