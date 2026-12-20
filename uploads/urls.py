from django.conf import settings
from django.urls import path

from uploads import views

app_name = "uploads"

urlpatterns = [path("presign/", views.presign, name="presign")]

if settings.LOCAL_UPLOADS:
    urlpatterns += [
        path("local/put/<str:token>/", views.local_put, name="local_put"),
        path("local/get/<str:token>/", views.local_get, name="local_get"),
    ]
