from django.db import models
from django.db.models import F, Sum

from orders.models import Order, PaymentKind


class PaymentQuerySet(models.QuerySet):
    def net(self):
        """Money received, less refunds."""
        received = self.filter(status__in=[Payment.Status.SUCCEEDED, Payment.Status.REFUNDED])
        return received.aggregate(net=Sum(F("amount") - F("refunded")))["net"] or 0


class Payment(models.Model):
    """One Stripe Checkout for an order. Created pending when the customer is sent to Stripe; only
    a verified webhook marks it succeeded or refunded."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"
        REFUNDED = "refunded", "Refunded"

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="payments")
    kind = models.CharField(max_length=10, choices=PaymentKind.choices)
    amount = models.DecimalField(max_digits=9, decimal_places=2)
    refunded = models.DecimalField(max_digits=9, decimal_places=2, default=0)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    provider = models.CharField(max_length=20, default="stripe")
    checkout_id = models.CharField(max_length=255, unique=True)
    payment_id = models.CharField(max_length=255, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = PaymentQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} ${self.amount} ({self.get_status_display()})"


class ProcessedWebhookEvent(models.Model):
    """Every provider event that was handled, so one that's delivered again is applied once."""

    provider = models.CharField(max_length=20)
    event_id = models.CharField(max_length=255)
    event_type = models.CharField(max_length=100)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]
        constraints = [
            models.UniqueConstraint(fields=["provider", "event_id"], name="unique_provider_event")
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.event_type}:{self.event_id}"
