import secrets
from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

from catalog.models import Variant

from .shipping.carriers import Carrier, tracking_url
from .states import US_STATES

# No 0/O, 1/I/L: references get read over the phone.
REFERENCE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def new_reference() -> str:
    return "".join(secrets.choice(REFERENCE_ALPHABET) for _ in range(8))


def new_token() -> str:
    """The secret in an order's link. Whoever has the link can see and approve the order."""
    return secrets.token_urlsafe(32)


class PaymentKind(models.TextChoices):
    FULL = "full", "Full payment"
    DEPOSIT = "deposit", "Deposit"
    BALANCE = "balance", "Balance"


class Order(models.Model):
    """A catalog purchase or a custom figurine, with every amount fixed when it was placed."""

    class Kind(models.TextChoices):
        CATALOG = "catalog", "Catalog"
        CUSTOM = "custom", "Custom figurine"

    class Status(models.TextChoices):
        """A custom order's finer steps (modeling, preview, approval) are on its CustomRequest;
        until it prints, the order itself stays Received."""

        PENDING = "pending", "Waiting for payment"
        RECEIVED = "received", "Received"
        PRINTING = "printing", "Printing"
        SHIPPED = "shipped", "Shipped"
        CANCELLED = "cancelled", "Cancelled"

    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CATALOG)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    reference = models.CharField(max_length=12, unique=True, default=new_reference, editable=False)
    token = models.CharField(max_length=64, unique=True, default=new_token, editable=False)

    name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=30, blank=True)
    address1 = models.CharField("street address", max_length=200)
    address2 = models.CharField("apartment, unit", max_length=200, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, choices=US_STATES)
    zip_code = models.CharField("ZIP code", max_length=10)

    subtotal = models.DecimalField(max_digits=9, decimal_places=2)
    shipping = models.DecimalField(max_digits=9, decimal_places=2)
    tax = models.DecimalField(max_digits=9, decimal_places=2)
    tax_label = models.CharField(max_length=80, blank=True)
    total = models.DecimalField(max_digits=9, decimal_places=2)
    # What's paid up front on a custom order; blank means the whole total is.
    deposit = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)

    carrier = models.CharField(max_length=10, choices=Carrier.choices, blank=True)
    tracking_number = models.CharField(max_length=60, blank=True)
    attention = models.TextField(
        blank=True, help_text="Something to check by hand. Clear it once it's sorted out."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    shipped_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.reference

    def get_absolute_url(self) -> str:
        return reverse("orders:status", args=[self.token])

    def amount_for(self, kind: str) -> Decimal:
        """What each payment must be. The deposit and the balance always add up to the total."""
        if kind == PaymentKind.FULL:
            return self.total
        return self.deposit if kind == PaymentKind.DEPOSIT else self.total - self.deposit

    @property
    def payment_due(self) -> str | None:
        """The PaymentKind the customer can pay right now, if any."""
        if self.status == self.Status.PENDING:
            return PaymentKind.FULL if self.deposit is None else PaymentKind.DEPOSIT
        custom_request = getattr(self, "custom_request", None)  # none on a catalog order
        if custom_request is not None and custom_request.balance_due:
            return PaymentKind.BALANCE
        return None

    @property
    def amount_due(self) -> Decimal:
        kind = self.payment_due
        return self.amount_for(kind) if kind else Decimal("0.00")

    @property
    def tracking_url(self) -> str:
        return tracking_url(self.carrier, self.tracking_number)

    def flag(self, reason: str) -> None:
        """Add something for the owner to check. The caller saves."""
        note = f"{timezone.localdate()}: {reason}"
        self.attention = f"{self.attention}\n{note}".strip()


class OrderItem(models.Model):
    """One line of an order. The name, options and price are copies, so the product can change or
    go away without changing the order."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    # Blank for a custom figurine.
    variant = models.ForeignKey(Variant, on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField(max_length=200)
    options = models.CharField(max_length=200, blank=True)
    add_ons = models.JSONField(default=list, blank=True)  # [{"name": "Gift box", "price": "4.00"}]
    unit_price = models.DecimalField(max_digits=9, decimal_places=2)  # add-ons included
    quantity = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["pk"]

    def __str__(self) -> str:
        return f"{self.quantity} × {self.title}"

    @property
    def title(self) -> str:
        """ "Tiny cat (Small, Black) + Gift box"."""
        title = f"{self.name} ({self.options})" if self.options else self.name
        return " + ".join([title, *(add_on["name"] for add_on in self.add_ons)])

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity


class StateTaxRate(models.Model):
    """Sales tax for one state (orders/tax.py). States that aren't listed are charged none."""

    state = models.CharField(max_length=2, choices=US_STATES, unique=True)
    percent = models.DecimalField(
        max_digits=6,
        decimal_places=4,
        validators=[MinValueValidator(0), MaxValueValidator(20)],
        help_text="For 6.25% enter 6.25.",
    )
    taxes_shipping = models.BooleanField(
        default=False, help_text="This state also taxes the shipping charge."
    )
    is_active = models.BooleanField(
        "collect", default=True, help_text="Only where you're registered to collect sales tax."
    )

    class Meta:
        ordering = ["state"]

    def __str__(self) -> str:
        return f"{self.get_state_display()} {self.percent.normalize():f}%"
