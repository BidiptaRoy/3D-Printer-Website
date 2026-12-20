"""What a verified payment event does to an order. Knows nothing about Stripe.

Called by a provider's webhook handler inside its transaction, after the event was recorded in
ProcessedWebhookEvent, so each effect is applied exactly once.
"""

import logging
from decimal import Decimal

from orders.emails import email_owner
from orders.models import Order

from .models import Payment
from .signals import payment_received

logger = logging.getLogger(__name__)


def _locked(checkout_id: str) -> tuple[Payment, Order] | None:
    """The payment for a checkout this site started, and its order, both locked."""
    order_id = (
        Payment.objects.filter(checkout_id=checkout_id).values_list("order_id", flat=True).first()
    )
    if order_id is None:
        # Normal when another site uses the same Stripe account: its events come here too.
        logger.info("Ignored an event for a checkout this site didn't start.")
        return None
    order = Order.objects.select_for_update().get(pk=order_id)
    return Payment.objects.select_for_update().get(checkout_id=checkout_id), order


def paid(*, checkout_id: str, payment_id: str, amount: Decimal) -> None:
    found = _locked(checkout_id)
    if found is None:
        return
    payment, order = found
    if payment.status in (Payment.Status.SUCCEEDED, Payment.Status.REFUNDED):
        return
    expected = order.payment_due
    payment.status = Payment.Status.SUCCEEDED
    payment.payment_id = payment_id
    payment.amount = amount
    payment.save()

    what = f"{payment.get_kind_display()} of ${amount}"
    if order.status == Order.Status.CANCELLED:
        _alert(order, f"{what} arrived on a cancelled order. Refund it in Stripe.")
    elif payment.kind != expected:
        _alert(order, f"{what} arrived, but it wasn't due. Refund it in Stripe if it's a repeat.")
    elif amount != order.amount_for(payment.kind):
        _alert(order, f"{what} arrived instead of ${order.amount_for(payment.kind)}. Check it.")
    else:
        payment_received.send(sender=Payment, order=order, kind=payment.kind)


def checkout_expired(*, checkout_id: str) -> None:
    """The customer never paid. The order stays, and its page can start another checkout."""
    Payment.objects.filter(checkout_id=checkout_id, status=Payment.Status.PENDING).update(
        status=Payment.Status.FAILED
    )


def refunded(*, payment_id: str, total_refunded: Decimal) -> None:
    """A refund made in the provider's dashboard. The total is cumulative, so repeated or late
    events can't count it twice."""
    payment = Payment.objects.select_for_update().filter(payment_id=payment_id).first()
    if payment is None or total_refunded <= payment.refunded:
        return
    payment.refunded = total_refunded
    if total_refunded >= payment.amount:
        payment.status = Payment.Status.REFUNDED
    payment.save()


def _alert(order: Order, problem: str) -> None:
    order.flag(problem)
    order.save(update_fields=["attention", "updated_at"])
    email_owner(order, "owner_attention", problem=problem)
