from django.db import models


class StoreSettings(models.Model):
    """The store's editable settings: one row, always pk 1. The brand name isn't here; it's the
    BRAND_NAME environment variable, so emails and checks can use it without the database."""

    hero_title = models.CharField(max_length=120, default="Your favorite people, 3D-printed")
    hero_text = models.TextField(
        default="Send us a photo and we'll turn it into a figurine you can hold. "
        "You approve the 3D model before we print it.",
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
