from django.conf import settings


def site(request) -> dict:
    """What the base template needs on every page. No database queries here."""
    return {
        "brand_name": settings.BRAND_NAME,
        "support_email": settings.SUPPORT_EMAIL,
        "analytics_token": settings.CLOUDFLARE_ANALYTICS_TOKEN,
    }
