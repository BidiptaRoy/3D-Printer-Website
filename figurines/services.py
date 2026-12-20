"""A custom figurine from order to delivery.

    Waiting for deposit → Received → Modeling → Preview ready → Approved → Printing → Shipped
                                        ↑____________│ (the customer asks for changes)

Every step locks the order first and then the request, the same order the payment ledger uses.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from catalog.models import ShippingClass
from core.models import StoreSettings
from orders.emails import email_customer, email_owner
from orders.models import Order, PaymentKind
from orders.services import InvalidTransition, NewItem, apply_status, create_order

from .models import CustomRequest, CustomRequestPhoto, FigurineSize
from .signals import ready_to_print

Status = CustomRequest.Status


class NotAllowed(Exception):
    """The customer can't do that now. The message is shown to them."""


# ---------- Placing the order ----------


@dataclass(frozen=True)
class FigurineDetails:
    size: FigurineSize
    photo_keys: list[str]  # already in private storage (PendingUpload.keep)
    with_base: bool = False
    engraving_text: str = ""  # on the base
    notes: str = field(default="", repr=False)


def price_of(size: FigurineSize, with_base: bool) -> Decimal:
    return size.price + (StoreSettings.load().engraved_base_price if with_base else 0)


@transaction.atomic
def create_custom_request(customer: dict, details: FigurineDetails) -> CustomRequest:
    """Save an unpaid custom order. Takes plain values, not a form, so something else (a chat
    assistant, a phone order) can place one the same way."""
    price = price_of(details.size, details.with_base)
    options = f"{details.size}, engraved base" if details.with_base else str(details.size)
    item = NewItem(
        name="Custom figurine",
        unit_price=price,
        shipping_class=ShippingClass.FIGURINE,
        options=options,
    )
    order = create_order(
        kind=Order.Kind.CUSTOM,
        customer=customer,
        items=[item],
        deposit_percent=StoreSettings.load().deposit_percent,
    )
    custom_request = CustomRequest.objects.create(
        order=order,
        size=details.size.height_cm,
        base=details.with_base,
        engraving_text=details.engraving_text if details.with_base else "",
        notes=details.notes,
        quote=price,
    )
    CustomRequestPhoto.objects.bulk_create(
        CustomRequestPhoto(custom_request=custom_request, image=key) for key in details.photo_keys
    )
    return custom_request


def lock(order_id: int) -> CustomRequest:
    """The request with its row and its order's locked. `.order` is the locked order."""
    order = Order.objects.select_for_update().get(pk=order_id)
    custom_request = CustomRequest.objects.select_for_update().get(order=order)
    custom_request.order = order
    return custom_request


# ---------- What staff do ----------

NEXT = {
    Status.AWAITING_DEPOSIT: {Status.CANCELLED},  # only a payment makes it Received
    Status.RECEIVED: {Status.MODELING, Status.PREVIEW_READY, Status.CANCELLED},
    Status.MODELING: {Status.PREVIEW_READY, Status.CANCELLED},
    # Back to Modeling without using up one of the customer's revisions. Only the customer
    # approves.
    Status.PREVIEW_READY: {Status.MODELING, Status.CANCELLED},
    Status.APPROVED: {Status.PRINTING, Status.CANCELLED},
    Status.PRINTING: {Status.SHIPPED, Status.CANCELLED},
    Status.SHIPPED: {Status.SHIPPED},  # again, to correct a tracking number
    Status.CANCELLED: set(),
}
# The steps the Order itself also goes through. Moving it sends the customer's email.
ORDER_STATUS = {
    Status.PRINTING: Order.Status.PRINTING,
    Status.SHIPPED: Order.Status.SHIPPED,
    Status.CANCELLED: Order.Status.CANCELLED,
}


@transaction.atomic
def set_status(
    order: Order, status: str, *, carrier: str = "", tracking_number: str = ""
) -> CustomRequest:
    """Move a custom request. Raises orders.services.InvalidTransition."""
    custom_request = lock(order.pk)
    if status not in NEXT[custom_request.status]:
        raise InvalidTransition(
            f"This request is {custom_request.get_status_display()}; "
            f"it can't become {Status(status).label}."
        )
    if status == Status.PREVIEW_READY and not custom_request.preview_glb:
        raise InvalidTransition("Upload the 3D preview (.glb) first.")
    if status == Status.PRINTING and not custom_request.balance_paid:
        raise InvalidTransition("The balance isn't paid yet.")

    if order_status := ORDER_STATUS.get(status):
        apply_status(
            custom_request.order, order_status, carrier=carrier, tracking_number=tracking_number
        )
    custom_request.status = status
    custom_request.save()
    if status == Status.PREVIEW_READY:
        email_customer(custom_request.order, "preview_ready")
    return custom_request


@transaction.atomic
def attach_files(order: Order, *, model_file: str = "", preview_glb: str = "") -> CustomRequest:
    """Save uploaded files (their storage keys) on the request."""
    custom_request = lock(order.pk)
    if preview_glb:
        if custom_request.status not in (Status.RECEIVED, Status.MODELING, Status.PREVIEW_READY):
            raise InvalidTransition("The preview can't change once the customer has approved it.")
        custom_request.preview_glb = preview_glb
    if model_file:
        custom_request.model_file = model_file
    custom_request.save()
    return custom_request


# ---------- What customers do ----------


def revisions_left(custom_request: CustomRequest) -> int:
    return max(0, StoreSettings.load().max_revisions - custom_request.revision_count)


@transaction.atomic
def approve_preview(order: Order, *, seen: str) -> CustomRequest:
    """The customer accepts the preview, which makes the balance payable. `seen` is the preview
    their page showed: if staff have replaced it since, they haven't approved the new one."""
    custom_request = lock(order.pk)
    if custom_request.status != Status.PREVIEW_READY:
        raise NotAllowed("There's no preview waiting for your approval right now.")
    if seen != custom_request.preview_glb.name:
        raise NotAllowed("We've just updated the preview. Please look at the new one first.")
    custom_request.status = Status.APPROVED
    custom_request.approved_at = timezone.now()
    if custom_request.order.amount_for(PaymentKind.BALANCE) > 0:
        custom_request.save()
    else:  # the deposit was everything
        mark_balance_paid(custom_request)
    email_customer(custom_request.order, "preview_approved", balance_due=custom_request.balance_due)
    return custom_request


def mark_balance_paid(custom_request: CustomRequest) -> None:
    """The caller has the order and the request locked."""
    custom_request.balance_paid = True
    custom_request.save()
    ready_to_print.send(sender=CustomRequest, custom_request=custom_request)


@transaction.atomic
def request_changes(order: Order, comment: str) -> CustomRequest:
    """Back to modeling with the customer's comment, a limited number of times."""
    custom_request = lock(order.pk)
    if custom_request.status != Status.PREVIEW_READY:
        raise NotAllowed("There's no preview to change right now.")
    if not revisions_left(custom_request):
        raise NotAllowed("You've used all your rounds of changes. Please email us instead.")
    custom_request.revision_count += 1
    heading = f"Round {custom_request.revision_count} ({timezone.localdate()}):"
    custom_request.revision_notes = "\n\n".join(
        part for part in (custom_request.revision_notes, f"{heading}\n{comment}") if part
    )
    custom_request.status = Status.MODELING
    custom_request.save()
    email_owner(custom_request.order, "owner_changes_requested", comment=comment)
    return custom_request
