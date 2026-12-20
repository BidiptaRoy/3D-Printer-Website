"""Stripe: hosted Checkout for every payment, and signature-verified webhooks. Adapted from
PhotoBoothWebsite.

Amounts always come from the saved order, never from anything the browser sent. Card data never
touches this server.
"""

import json
import logging
from decimal import Decimal

import stripe
from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest

from orders.models import Order, PaymentKind
from payments import ledger
from payments.models import Payment, ProcessedWebhookEvent

from .base import PaymentError

logger = logging.getLogger(__name__)

NAME = "stripe"
CURRENCY = "usd"


def to_cents(amount: Decimal) -> int:
    return int((amount * 100).to_integral_value())


def from_cents(cents: int) -> Decimal:
    return (Decimal(cents) / 100).quantize(Decimal("0.01"))


def _line(name: str, amount: Decimal, quantity: int = 1, **product) -> dict:
    return {
        "quantity": quantity,
        "price_data": {
            "currency": CURRENCY,
            "unit_amount": to_cents(amount),
            "product_data": {"name": name[:250], **product},
        },
    }


def _line_items(order: Order, kind: str) -> list[dict]:
    """What the customer sees on Stripe's page. Adds up to `order.amount_for(kind)`."""
    if kind != PaymentKind.FULL:
        what = ", ".join(item.title for item in order.items.all())
        name = f"{PaymentKind(kind).label} for order {order.reference}: {what}"
        # The whole price, before they pay part of it.
        extras = " and ".join(["shipping", *(["sales tax"] if order.tax else [])])
        explanation = f"The total is ${order.total}, including {extras}. "
        if kind == PaymentKind.DEPOSIT:
            rest = order.amount_for(PaymentKind.BALANCE)
            explanation += f"The balance of ${rest} is due after you approve the 3D preview."
        else:
            explanation += f"You've already paid ${order.deposit}."
        return [_line(name, order.amount_for(kind), description=explanation)]
    lines = [_line(item.title, item.unit_price, item.quantity) for item in order.items.all()]
    if order.shipping:
        lines.append(_line("Shipping", order.shipping))
    if order.tax:
        lines.append(_line(order.tax_label, order.tax))
    return lines


class StripeProvider:
    @property
    def client(self) -> "stripe.StripeClient":
        return stripe.StripeClient(settings.STRIPE_SECRET_KEY, max_network_retries=2)

    def start_checkout(self, order: Order, kind: str) -> str:
        """Reuses a checkout that's still open. If one was already paid and its webhook just hasn't
        arrived, returns the order page instead, so nobody pays twice."""
        try:
            return self._start_checkout(order, kind)
        except stripe.StripeError as error:
            # Type and code only: the message can repeat what the customer typed.
            logger.error("Stripe checkout failed: %s %s", type(error).__name__, error.code)
            raise PaymentError from error

    def _start_checkout(self, order: Order, kind: str) -> str:
        sessions = self.client.v1.checkout.sessions
        order_url = settings.SITE_URL + order.get_absolute_url()
        attempts = order.payments.filter(kind=kind)
        for payment in attempts.filter(status=Payment.Status.PENDING):
            session = sessions.retrieve(payment.checkout_id)
            if session.status == "open":
                return session.url
            if session.status == "complete":
                return f"{order_url}?paid=1"

        metadata = {"order": order.reference, "payment": kind}
        session = sessions.create(
            {
                "mode": "payment",
                "client_reference_id": order.reference,
                "customer_email": order.email,
                "line_items": _line_items(order, kind),
                "allowed_payment_method_types": ["card"],  # includes Apple Pay and Google Pay
                "metadata": metadata,
                "payment_intent_data": {
                    "metadata": metadata,
                    "description": f"{settings.BRAND_NAME} order {order.reference}",
                },
                "success_url": f"{order_url}?paid=1",
                "cancel_url": order_url,
            },
            # A double click gets the same checkout back instead of a second one.
            {"idempotency_key": f"checkout-{order.reference}-{kind}-{attempts.count()}"},
        )
        Payment.objects.get_or_create(
            checkout_id=session.id,
            defaults={
                "order": order,
                "kind": kind,
                "amount": order.amount_for(kind),
                "provider": NAME,
            },
        )
        return session.url

    # ---------- Webhooks ----------

    def handle_webhook(self, request: HttpRequest) -> HttpResponse:
        payload = request.body
        try:
            stripe.WebhookSignature.verify_header(
                payload,
                request.headers.get("Stripe-Signature"),
                settings.STRIPE_WEBHOOK_SECRET,
                stripe.Webhook.DEFAULT_TOLERANCE,
            )
            event = json.loads(payload)
            event_id, event_type = event["id"], event["type"]
            obj = event["data"]["object"]
        except (stripe.SignatureVerificationError, ValueError, KeyError, TypeError):
            return HttpResponseBadRequest("Invalid webhook")

        handler = getattr(self, "_on_" + event_type.replace(".", "_"), None)
        if handler is None:
            return HttpResponse(status=200)  # not an event we act on

        with transaction.atomic():
            try:
                with transaction.atomic():
                    ProcessedWebhookEvent.objects.create(
                        provider=NAME, event_id=event_id, event_type=event_type
                    )
            except IntegrityError:
                return HttpResponse(status=200)  # already handled; Stripe sent it again
            handler(obj)
        return HttpResponse(status=200)

    def _on_checkout_session_completed(self, obj):
        if obj.get("payment_status") == "paid":
            ledger.paid(
                checkout_id=obj["id"],
                payment_id=obj.get("payment_intent") or "",
                amount=from_cents(obj["amount_total"]),
            )

    def _on_checkout_session_expired(self, obj):
        ledger.checkout_expired(checkout_id=obj["id"])

    def _on_charge_refunded(self, obj):
        if obj.get("payment_intent"):
            ledger.refunded(
                payment_id=obj["payment_intent"],
                total_refunded=from_cents(obj["amount_refunded"]),
            )
