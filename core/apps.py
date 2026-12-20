from django.apps import AppConfig
from django.conf import settings


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"

    def ready(self) -> None:
        from django.contrib import admin

        from core import checks  # noqa: F401  (registers the system checks)

        admin.site.site_header = admin.site.site_title = f"{settings.BRAND_NAME} staff"
        admin.site.index_title = "Store admin"
