from django.contrib import admin
from django.urls import path

from production import views

app_name = "production"


def staff(route: str, view, name: str):
    """Every page here needs a staff login with its second factor, exactly like the admin's own."""
    return path(route, admin.site.admin_view(view), name=name)


urlpatterns = [
    staff("", views.board, "board"),
    staff("orders/<int:pk>/", views.order, "order"),
    staff("orders/<int:pk>/move/", views.move_order, "move_order"),
    staff("orders/<int:pk>/files/", views.figurine_files, "figurine_files"),
    staff("orders/<int:pk>/files/<str:which>/", views.figurine_file, "figurine_file"),
    staff("orders/<int:pk>/checked/", views.clear_attention, "clear_attention"),
    staff("jobs/<int:pk>/", views.job, "job"),
    staff("jobs/<int:pk>/move/", views.move_job, "move_job"),
    staff("jobs/<int:pk>/file/", views.print_file, "print_file"),
    staff("jobs/<int:pk>/files/<str:which>/", views.job_file, "job_file"),
    staff("quotes/", views.quotes, "quotes"),
    staff("emails/", views.emails, "emails"),
    staff("emails/<int:pk>/resend/", views.resend_email, "resend_email"),
]
