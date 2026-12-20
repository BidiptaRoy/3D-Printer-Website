from django.urls import path

from favors import views

app_name = "favors"

urlpatterns = [
    path("event-favors/", views.new_quote, name="new"),
    path("event-favors/thanks/", views.thanks, name="thanks"),
]
