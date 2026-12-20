import json

import stripe
from django.conf import settings
from django.urls import reverse

WEBHOOK = reverse("payments:stripe_webhook")


def send_event(client, event_type: str, obj: dict, *, event_id="evt_1", secret=None):
    """Post an event the way Stripe does, signed."""
    payload = json.dumps({"id": event_id, "type": event_type, "data": {"object": obj}})
    header = stripe.WebhookSignature.generate_signature_header(
        payload, secret or settings.STRIPE_WEBHOOK_SECRET
    )
    return client.post(
        WEBHOOK, payload, content_type="application/json", HTTP_STRIPE_SIGNATURE=header
    )


def pay_checkout(client, payment, *, event_id=None, **overrides):
    """Stripe's event for `payment`'s checkout having been paid."""
    obj = {
        "id": payment.checkout_id,
        "payment_status": "paid",
        "payment_intent": f"pi_{payment.pk}",
        "amount_total": int(payment.amount * 100),
        **overrides,
    }
    event_id = event_id or f"evt_paid_{payment.pk}"
    return send_event(client, "checkout.session.completed", obj, event_id=event_id)
