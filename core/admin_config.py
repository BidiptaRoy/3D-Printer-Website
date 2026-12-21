from django.contrib.admin.apps import AdminConfig


class SecureAdminConfig(AdminConfig):
    """Replaces django.contrib.admin in INSTALLED_APPS so `admin.site` is the two-factor site.

    Kept apart from core/admin_site.py, which needs models and so can't load this early.
    """

    default_site = "core.admin_site.SecureAdminSite"
