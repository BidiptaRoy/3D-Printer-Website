"""Placing orders and moving them along. Views, webhooks and the dashboard all go through here."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from catalog.models import Variant

from .cart import CartLine
from .emails import email_customer
from .models import Order, OrderItem
from .shipping import get_shipping_provider
from .shipping.base import Destination, Parcel
from .tax import CENT, get_tax_calculator

Status = Order.Status


class InvalidTransition(Exception):
    """The order can't go there from where it is. The message is for staff."""


# ---------- Placing an order ----------


@dataclass(frozen=True)
class NewItem:
    name: str
    unit_price: Decimal  # add-ons included
    shipping_class: str
    quantity: int = 1
    options: str = ""
    add_ons: list[dict] = field(default_factory=list)
    variant: Variant | None = None

    @classmethod
    def from_cart(cls, line: CartLine) -> "NewItem":
        return cls(
            name=line.variant.product.name,
            unit_price=line.unit_price,
            shipping_class=line.variant.product.shipping_class,
            quantity=line.quantity,
            options=line.variant.options,
            add_ons=[{"name": a.name, "price": str(a.price)} for a in line.add_ons],
            variant=line.variant,
        )


@transaction.atomic
def create_order(
    *,
    kind: str,
    customer: dict,
    items: Iterable[NewItem],
    deposit_percent: Decimal | None = None,
) -> Order:
    """Save an unpaid order with its final shipping, tax and total. `customer` has Order's own
    contact and address fields."""
    items = list(items)
    to = Destination(customer["state"], customer["zip_code"])
    subtotal = sum((item.unit_price * item.quantity for item in items), Decimal("0.00"))
    classes = frozenset(item.shipping_class for item in items)
    shipping = get_shipping_provider().quote(Parcel(subtotal, classes), to)
    tax = get_tax_calculator().calculate(subtotal=subtotal, shipping=shipping, to=to)
    total = subtotal + shipping + tax.amount
    deposit = None
    if deposit_percent is not None:
        deposit = (total * deposit_percent / 100).quantize(CENT, ROUND_HALF_UP)

    order = Order.objects.create(
        kind=kind,
        **customer,
        subtotal=subtotal,
        shipping=shipping,
        tax=tax.amount,
        tax_label=tax.label,
        total=total,
        deposit=deposit,
    )
    OrderItem.objects.bulk_create(
        OrderItem(
            order=order,
            variant=item.variant,
            name=item.name,
            options=item.options,
            add_ons=item.add_ons,
            unit_price=item.unit_price,
            quantity=item.quantity,
        )
        for item in items
    )
    return order


# ---------- Moving it along ----------

# Where staff can take a catalog order. Only a payment makes a pending order Received, and a
# custom order follows its CustomRequest instead.
NEXT = {
    Status.PENDING: {Status.CANCELLED},
    Status.RECEIVED: {Status.PRINTING, Status.SHIPPED, Status.CANCELLED},
    Status.PRINTING: {Status.RECEIVED, Status.SHIPPED, Status.CANCELLED},
    # Again, to correct a tracking number.
    Status.SHIPPED: {Status.SHIPPED},
    Status.CANCELLED: set(),
}
# Going back to Received and cancelling send nothing: those need a personal message.
CUSTOMER_EMAILS = {Status.PRINTING: "order_printing", Status.SHIPPED: "order_shipped"}


@transaction.atomic
def set_status(order: Order, status: str, *, carrier: str = "", tracking_number: str = "") -> Order:
    """Move a catalog order. Shipping it needs a tracking number."""
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.kind != Order.Kind.CATALOG:
        raise InvalidTransition("Custom orders move with their custom request.")
    if status not in NEXT[order.status]:
        raise InvalidTransition(
            f"This order is {order.get_status_display()}; it can't become {Status(status).label}."
        )
    apply_status(order, status, carrier=carrier, tracking_number=tracking_number)
    return order


def apply_status(
    order: Order, status: str, *, carrier: str = "", tracking_number: str = ""
) -> None:
    """Save the status on a locked order and email the customer. The caller has checked that the
    order may go there."""
    if status == Status.SHIPPED:
        tracking_number = "".join(tracking_number.split())
        if not (carrier and tracking_number):
            raise InvalidTransition("Enter the carrier and the tracking number first.")
        order.carrier, order.tracking_number = carrier, tracking_number
        order.shipped_at = order.shipped_at or timezone.now()
    order.status = status
    order.save()
    if template := CUSTOMER_EMAILS.get(status):
        email_customer(order, template)
