from typing import Protocol

from django.http import HttpRequest, HttpResponse

from orders.models import Order


class PaymentError(Exception):
    """The provider couldn't start a payment. The customer can try again."""


class PaymentProvider(Protocol):
    def start_checkout(self, order: Order, kind: str) -> str:
        """Open a hosted payment page for the order's full amount, deposit or balance, and return
        its URL. Raises PaymentError."""
        ...

    def handle_webhook(self, request: HttpRequest) -> HttpResponse:
        """Verify the signature, apply the event once, and respond."""
        ...
