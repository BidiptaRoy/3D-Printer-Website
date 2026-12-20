"""What the shop sells. Every price here is copied onto an order when it's placed, so editing or
hiding something never changes an order that already exists."""

from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse

from uploads.storage import private_storage


class ShippingClass(models.TextChoices):
    """Which flat rate applies (Store settings)."""

    SMALL = "small", "Small item"
    FIGURINE = "figurine", "Figurine"


class ProductQuerySet(models.QuerySet):
    def for_sale(self):
        """Active, with at least one variant that can be bought."""
        return self.filter(is_active=True, variants__is_active=True).distinct()

    def with_cards(self):
        """What a product card shows: the cheapest price and the photos."""
        cheapest = models.Min("variants__price", filter=models.Q(variants__is_active=True))
        return self.annotate(price_from=cheapest).prefetch_related("images")


class Product(models.Model):
    name = models.CharField(max_length=120)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True, help_text="Markdown is allowed.")
    model_glb = models.FileField("3D preview", blank=True, max_length=255)
    shipping_class = models.CharField(
        max_length=10, choices=ShippingClass.choices, default=ShippingClass.SMALL
    )
    is_active = models.BooleanField("for sale", default=True)
    featured = models.BooleanField(default=False, help_text="Show on the home page.")
    position = models.PositiveSmallIntegerField(default=0, help_text="Lower comes first.")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ProductQuerySet.as_manager()

    class Meta:
        ordering = ["position", "name"]

    def __str__(self) -> str:
        return self.name

    def get_absolute_url(self) -> str:
        return reverse("catalog:product", args=[self.slug])

    @property
    def main_image(self):
        """The first photo, from the prefetched ones."""
        return next(iter(self.images.all()), None)


class ProductImage(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    image = models.FileField(max_length=255)
    alt = models.CharField(
        "description",
        max_length=200,
        blank=True,
        help_text="For people who can't see the photo. Blank uses the product's name.",
    )
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self) -> str:
        return self.alt or f"Photo {self.pk}"


class Variant(models.Model):
    """One buyable version of a product. A product with no choices still has one, with size and
    color left blank."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    size = models.CharField(max_length=40, blank=True)
    color = models.CharField(max_length=40, blank=True)
    price = models.DecimalField(
        max_digits=8, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    print_file = models.FileField(
        storage=private_storage,
        blank=True,
        max_length=255,
        help_text="Private. Copied to the print job when this is ordered.",
    )
    is_active = models.BooleanField("for sale", default=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "price", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "size", "color"],
                name="unique_variant",
                violation_error_message="This product already has that size and color.",
            )
        ]

    def __str__(self) -> str:
        return f"{self.product.name} ({self.options})" if self.options else self.product.name

    @property
    def options(self) -> str:
        """ "Large, Red", or "" when there's nothing to choose."""
        return ", ".join(part for part in (self.size, self.color) if part)


class AddOn(models.Model):
    """An optional extra for a product, such as gift wrapping. Charged once per item."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="add_ons")
    name = models.CharField(max_length=80)
    price = models.DecimalField(max_digits=8, decimal_places=2, validators=[MinValueValidator(0)])
    is_active = models.BooleanField("for sale", default=True)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]
        verbose_name = "add-on"

    def __str__(self) -> str:
        return self.name
