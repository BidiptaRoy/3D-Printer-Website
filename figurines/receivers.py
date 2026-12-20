from django.db import transaction
from django.dispatch import receiver
from django.utils import timezone

from orders.emails import email_customer, email_owner
from orders.models import Order, PaymentKind
from payments.signals import payment_received

from .modeling import generate_model_from_photo
from .models import CustomRequest
from .services import mark_balance_paid


@receiver(payment_received)
def receive_custom_payment(sender, order: Order, kind: str, **kwargs):
    if order.kind != Order.Kind.CUSTOM:
        return
    custom_request = CustomRequest.objects.select_for_update().get(order=order)
    custom_request.order = order
    if kind == PaymentKind.DEPOSIT:
        order.status = Order.Status.RECEIVED
        order.paid_at = timezone.now()
        order.save()
        custom_request.deposit_paid = True
        custom_request.status = CustomRequest.Status.RECEIVED
        custom_request.save()
        email_customer(order, "custom_received")
        email_owner(order, "owner_new_custom", custom_request=custom_request)
        # After the commit: a provider's API mustn't hold the webhook's locks.
        transaction.on_commit(lambda: generate_model_from_photo(custom_request), robust=True)
    elif kind == PaymentKind.BALANCE:
        mark_balance_paid(custom_request)
        email_customer(order, "balance_received")
        email_owner(order, "owner_balance_paid")
