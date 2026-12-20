"""What a shipping provider does. The store uses the one named in settings.SHIPPING_PROVIDER."""

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from orders.models import Order


@dataclass(frozen=True)
class Destination:
    state: str
    zip_code: str


@dataclass(frozen=True)
class Parcel:
    """What's being shipped. A provider that quotes by weight would add it here."""

    subtotal: Decimal
    shipping_classes: frozenset[str]  # catalog.ShippingClass values


@dataclass(frozen=True)
class Label:
    carrier: str
    tracking_number: str
    pdf_url: str


class ShippingProvider(Protocol):
    def quote(self, parcel: Parcel, destination: Destination) -> Decimal:
        """The shipping charge for an order."""
        ...

    def buy_label(self, order: "Order") -> Label:
        """Buy a label for a paid order. Raises NotImplementedError where labels are bought by
        hand; staff then type in the tracking number."""
        ...
