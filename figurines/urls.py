from django.urls import path

from figurines import views

app_name = "figurines"

urlpatterns = [
    path("custom/", views.new_figurine, name="new"),
    path("orders/<str:token>/approve/", views.approve, name="approve"),
    path("orders/<str:token>/changes/", views.changes, name="changes"),
    path("orders/<str:token>/status.json", views.status_json, name="status_json"),
]
