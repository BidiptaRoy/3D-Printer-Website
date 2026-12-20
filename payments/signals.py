from django.dispatch import Signal

# A verified payment came in. Sent inside the webhook's transaction with `order` (its row locked)
# and `kind` (a PaymentKind). A receiver that raises undoes everything, and Stripe tries again.
payment_received = Signal()
