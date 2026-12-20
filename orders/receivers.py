from django.dispatch import receiver
from django.utils import timezone

from payments.signals import payment_received

from .emails import email_customer, email_owner
from .models import Order


@receiver(payment_received)
def receive_catalog_order(sender, order: Order, **kwargs):
    if order.kind != Order.Kind.CATALOG:
        return
    order.status = Order.Status.RECEIVED
    order.paid_at = timezone.now()
    order.save()
    email_customer(order, "order_received")
    email_owner(order, "owner_new_order")
