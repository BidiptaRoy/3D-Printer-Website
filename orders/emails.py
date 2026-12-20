"""Emails about an order. Every one is sent after the change it's about has been committed."""

from django.conf import settings
from django.urls import reverse

from notifications.emails import notify_owner, send_email_on_commit

from .models import Order


def _context(order: Order) -> dict:
    return {
        "order": order,
        "items": list(order.items.all()),
        "order_url": settings.SITE_URL + order.get_absolute_url(),
    }


def email_customer(order: Order, template: str, **extra) -> None:
    send_email_on_commit(template, order.email, _context(order) | extra)


def email_owner(order: Order, template: str, **extra) -> None:
    staff_url = settings.SITE_URL + reverse("admin:orders_order_change", args=[order.pk])
    notify_owner(template, _context(order) | {"staff_url": staff_url} | extra)
