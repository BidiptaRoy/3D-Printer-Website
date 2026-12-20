from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class StoreSettings(models.Model):
    """The store's editable settings: one row, always pk 1. The brand name isn't here; it's the
    BRAND_NAME environment variable, so emails and checks can use it without the database."""

    hero_title = models.CharField(max_length=120, default="Your favorite people, 3D-printed")
    hero_text = models.TextField(
        default="Send us a photo and we'll turn it into a figurine you can hold. "
        "You approve the 3D model before we print it.",
    )

    shipping_small = models.DecimalField(
        "shipping, small items",
        max_digits=6,
        decimal_places=2,
        default=Decimal("5.00"),
        validators=[MinValueValidator(0)],
        help_text="Flat US rate for an order with no figurine in it.",
    )
    shipping_figurine = models.DecimalField(
        "shipping, figurines",
        max_digits=6,
        decimal_places=2,
        default=Decimal("7.00"),
        validators=[MinValueValidator(0)],
        help_text="Flat US rate for an order with a figurine in it.",
    )
    free_shipping_from = models.DecimalField(
        max_digits=7,
        decimal_places=2,
        default=Decimal("75.00"),
        null=True,
        blank=True,
        help_text="Shipping is free when the items come to this much. Blank: never free.",
    )
    tax_enabled = models.BooleanField(
        "charge sales tax",
        default=True,
        help_text="The rates are under State tax rates. Off: no order is charged tax.",
    )

    engraved_base_price = models.DecimalField(
        max_digits=6, decimal_places=2, default=Decimal("15.00"), validators=[MinValueValidator(0)]
    )
    deposit_percent = models.PositiveSmallIntegerField(
        default=50,
        validators=[MinValueValidator(1), MaxValueValidator(100)],
        help_text="Paid up front on a custom figurine, as a share of the whole total.",
    )
    max_revisions = models.PositiveSmallIntegerField(
        default=2, help_text="How often a customer can ask for changes to a preview."
    )

    class Meta:
        verbose_name = verbose_name_plural = "store settings"

    def __str__(self) -> str:
        return "Store settings"

    def save(self, *args, **kwargs) -> None:
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls) -> "StoreSettings":
        return cls.objects.get_or_create(pk=1)[0]


class Page(models.Model):
    """An editable text page: FAQ, Shipping, Returns, Privacy, Terms."""

    slug = models.SlugField(unique=True, help_text="The page's address: faq → /faq/")
    title = models.CharField(max_length=120)
    body = models.TextField(help_text="Markdown: ## heading, - list item, [link](https://…)")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title"]

    def __str__(self) -> str:
        return self.title

    def get_absolute_url(self) -> str:
        from django.urls import reverse

        return reverse("core:page", args=[self.slug])


class RateLimitWindow(models.Model):
    """How many requests one client made to one endpoint in one time window (core/ratelimit.py)."""

    key = models.CharField(max_length=200)
    window_start = models.DateTimeField(db_index=True)
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["key", "window_start"], name="unique_rate_window")
        ]

    def __str__(self) -> str:
        return f"{self.key} at {self.window_start}: {self.count}"
