from django.apps import AppConfig


class FigurinesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "figurines"

    def ready(self) -> None:
        from figurines import receivers  # noqa: F401  (what a payment does to a custom request)
