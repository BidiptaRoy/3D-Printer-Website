from decimal import Decimal

from catalog.models import ShippingClass
from core.models import StoreSettings

from .base import Destination, Label, Parcel


class FlatRateShipping:
    """One charge per order, set in Store settings: the figurine rate if there's a figurine in it,
    otherwise the small-item rate, and free from a certain subtotal."""

    def quote(self, parcel: Parcel, destination: Destination) -> Decimal:
        store = StoreSettings.load()
        threshold = store.free_shipping_from
        if threshold is not None and parcel.subtotal >= threshold:
            return Decimal("0.00")
        if ShippingClass.FIGURINE in parcel.shipping_classes:
            return store.shipping_figurine
        return store.shipping_small

    def buy_label(self, order) -> Label:
        raise NotImplementedError("Labels are bought by hand on Pirate Ship.")
