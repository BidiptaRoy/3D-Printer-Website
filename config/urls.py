from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    # Staff path comes from DJANGO_ADMIN_URL, never the default /admin/.
    path(settings.ADMIN_URL, admin.site.urls),
    path("", include("core.urls")),  # last: it has the catch-all for editable pages
]
