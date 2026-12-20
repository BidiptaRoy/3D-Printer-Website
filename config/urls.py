from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    # Staff path comes from DJANGO_ADMIN_URL, never the default /admin/.
    path(f"{settings.ADMIN_URL}production/", include("production.urls")),
    path(settings.ADMIN_URL, admin.site.urls),
    path("shop/", include("catalog.urls")),
    path("payments/", include("payments.urls")),
    path("uploads/", include("uploads.urls")),
    path("api/", include("production.api_urls")),
    path("", include("figurines.urls")),
    path("", include("favors.urls")),
    path("", include("orders.urls")),
    *static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT / "public"),  # DEBUG only
    path("", include("core.urls")),  # last: it has the catch-all for editable pages
]
