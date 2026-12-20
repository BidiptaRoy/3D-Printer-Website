from django.conf import settings
from django.core.checks import Error, Tags, register


@register(Tags.security, deploy=True)
def check_email_settings(app_configs, **kwargs):
    errors = []
    if not settings.EMAIL_PROVIDER:
        errors.append(
            Error("EMAIL_PROVIDER isn't set, so every email would fail.", id="notifications.E001")
        )
    if "@" not in settings.OWNER_EMAIL:
        errors.append(
            Error("OWNER_EMAIL isn't set, so you'd hear of no orders.", id="notifications.E002")
        )
    return errors
