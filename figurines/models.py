from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models

from orders.models import Order
from uploads.storage import private_storage


class FigurineSize(models.Model):
    height_cm = models.PositiveSmallIntegerField("height in cm", unique=True)
    price = models.DecimalField(
        max_digits=8, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    is_active = models.BooleanField("offered", default=True)

    class Meta:
        ordering = ["height_cm"]

    def __str__(self) -> str:
        return f"{self.height_cm} cm"


class CustomRequest(models.Model):
    """A figurine made from a customer's photos. Who it's for, the address, the amounts and the
    tracking number are on its Order; this is everything about making it."""

    class Status(models.TextChoices):
        AWAITING_DEPOSIT = "awaiting_deposit", "Waiting for deposit"
        RECEIVED = "received", "Received"
        MODELING = "modeling", "Modeling"
        PREVIEW_READY = "preview_ready", "Preview ready"
        APPROVED = "approved", "Approved"
        PRINTING = "printing", "Printing"
        SHIPPED = "shipped", "Shipped"
        CANCELLED = "cancelled", "Cancelled"

    class AIStatus(models.TextChoices):
        """Where a photo-to-model task is (figurines/modeling)."""

        NONE = "", "Not started"
        MANUAL = "manual", "Modeled by hand"
        RUNNING = "running", "Running"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="custom_request")
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.AWAITING_DEPOSIT, db_index=True
    )

    size = models.PositiveSmallIntegerField("height in cm")
    base = models.BooleanField("engraved wooden base", default=False)
    engraving_text = models.CharField(max_length=60, blank=True)
    notes = models.TextField(blank=True, max_length=2000)
    quote = models.DecimalField(
        max_digits=9, decimal_places=2, help_text="The figurine and base, before shipping and tax."
    )

    model_file = models.FileField("print file", storage=private_storage, blank=True, max_length=255)
    preview_glb = models.FileField(
        "3D preview", storage=private_storage, blank=True, max_length=255
    )

    deposit_paid = models.BooleanField(default=False)
    balance_paid = models.BooleanField(default=False)

    revision_count = models.PositiveSmallIntegerField(default=0)
    revision_notes = models.TextField(blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    ai_provider = models.CharField(max_length=30, blank=True)
    ai_task_id = models.CharField(max_length=255, blank=True, db_index=True)
    ai_status = models.CharField(
        max_length=10, choices=AIStatus.choices, default=AIStatus.NONE, blank=True
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.order.reference} ({self.size} cm)"

    @property
    def balance_due(self) -> bool:
        """The customer can pay the balance: they've approved the preview and haven't paid yet."""
        return self.status == self.Status.APPROVED and not self.balance_paid

    @property
    def preview_visible(self) -> bool:
        """The customer sees a preview once staff have marked it ready, not while it's drafted."""
        return bool(self.preview_glb) and self.status in (
            self.Status.PREVIEW_READY,
            self.Status.APPROVED,
            self.Status.PRINTING,
            self.Status.SHIPPED,
        )


class CustomRequestPhoto(models.Model):
    custom_request = models.ForeignKey(
        CustomRequest, on_delete=models.CASCADE, related_name="photos"
    )
    image = models.FileField(storage=private_storage, max_length=255)

    class Meta:
        ordering = ["pk"]

    def __str__(self) -> str:
        return self.image.name
