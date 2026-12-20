from django.urls import path

from production import api

app_name = "print_agent"

urlpatterns = [
    path("print-jobs/next", api.next_job, name="next"),
    path("print-jobs/<int:pk>/gcode-upload", api.gcode_upload, name="gcode_upload"),
    path("print-jobs/<int:pk>/status", api.job_status, name="status"),
]
