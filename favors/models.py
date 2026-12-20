from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class QuoteRequest(models.Model):
    """Someone wants favors for an event. It's answered by email; nothing is paid here."""

    class ItemType(models.TextChoices):
        KEYCHAINS = "keychains", "Keychains"
        MINI_FIGURINES = "mini_figurines", "Mini figurines"
        NAME_TAGS = "name_tags", "Name tags or place cards"
        CAKE_TOPPERS = "cake_toppers", "Cake toppers"
        ORNAMENTS = "ornaments", "Ornaments"
        OTHER = "other", "Something else"

    class Status(models.TextChoices):
        NEW = "new", "New"
        QUOTED = "quoted", "Quoted"
        CLOSED = "closed", "Closed"

    name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=30, blank=True)
    event_date = models.DateField()
    item_type = models.CharField("what would you like?", max_length=20, choices=ItemType.choices)
    quantity = models.PositiveIntegerField(
        "how many?", validators=[MinValueValidator(1), MaxValueValidator(10_000)]
    )
    names = models.JSONField(default=list, blank=True, help_text="From the customer's CSV.")
    details = models.TextField(max_length=3000, blank=True)

    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.NEW, db_index=True
    )
    staff_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.quantity} {self.get_item_type_display().lower()} for {self.name}"
