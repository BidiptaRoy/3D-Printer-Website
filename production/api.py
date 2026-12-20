"""The JSON API for the print agent, a program on the workshop PC that slices jobs and sends them
to the printer. docs/PRINT_AGENT_API.md describes it for whoever writes that program.

The agent can't start a print or say that one was started: a person checks the plate, presses Start
on the printer and marks the job Printing in the dashboard.
"""

import json
import secrets
from functools import wraps
from pathlib import PurePosixPath

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

from orders.models import Order
from orders.services import InvalidTransition
from uploads.kinds import KINDS
from uploads.services import check_upload, start_upload

from .models import PrintJob
from .services import set_job_status

Status = PrintJob.Status
AGENT_MAY_SET = (Status.SLICED, Status.UPLOADED, Status.DONE, Status.FAILED)


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def agent_api(method: str):
    """A JSON endpoint for the holder of PRINT_AGENT_TOKEN, and nobody else."""

    def decorator(view):
        @csrf_exempt  # there's no cookie to abuse: the token is in a header
        @never_cache
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not _has_token(request):
                response = JsonResponse({"error": "A valid token is needed."}, status=401)
                response["WWW-Authenticate"] = "Bearer"
                return response
            if request.method != method:
                response = JsonResponse({"error": f"Use {method}."}, status=405)
                response["Allow"] = method
                return response
            try:
                return view(request, *args, **kwargs)
            except PrintJob.DoesNotExist:
                return JsonResponse({"error": "There's no such print job."}, status=404)
            except InvalidTransition as error:
                return JsonResponse({"error": str(error)}, status=409)
            except ValidationError as error:
                return JsonResponse({"error": " ".join(error.messages)}, status=400)
            except Refused as error:
                return JsonResponse({"error": str(error)}, status=error.status)

        return wrapper

    return decorator


def _has_token(request: HttpRequest) -> bool:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    expected = settings.PRINT_AGENT_TOKEN
    # With no token set, the API is off.
    return (
        bool(expected)
        and scheme.lower() == "bearer"
        and secrets.compare_digest(token.strip().encode(), expected.encode())
    )


def _body(request: HttpRequest) -> dict:
    try:
        body = json.loads(request.body)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise Refused(400, "Send a JSON object.")
    return body


def _text(body: dict, name: str, max_length: int) -> str:
    value = body.get(name, "")
    if not isinstance(value, str) or "\0" in value:
        raise Refused(400, f"{name} must be text.")
    return value.strip()[:max_length]


@agent_api("GET")
def next_job(request) -> HttpResponse:
    """The oldest job that has a file to slice, or 204. Asking doesn't change anything."""
    job = (
        PrintJob.objects.filter(status=Status.QUEUED)
        .exclude(stl_file="")
        .exclude(order_item__order__status=Order.Status.CANCELLED)
        .select_related("order_item__order")
        .first()
    )
    if job is None:
        return HttpResponse(status=204)
    key = job.stl_file.name
    filename = f"{job.order.reference}-job{job.pk}{PurePosixPath(key).suffix}"
    return JsonResponse(
        {
            "id": job.pk,
            "status": job.status,
            "order": job.order.reference,
            "item": job.order_item.title,
            "quantity": job.order_item.quantity,
            "notes": job.notes,
            "stl_file": key,
            "filename": filename,
            "stl_url": request.build_absolute_uri(job.stl_file.storage.download_url(key, filename)),
        }
    )


@agent_api("POST")
def gcode_upload(request, pk: int) -> JsonResponse:
    """Where to PUT the sliced file, straight to storage."""
    PrintJob.objects.get(pk=pk)
    body = _body(request)
    size = body.get("size")
    if type(size) is not int:
        raise Refused(400, "size must be the file's size in bytes.")
    upload, token = start_upload(KINDS["gcode"], _text(body, "filename", 255), size)
    return JsonResponse(
        {
            "method": "PUT",
            "url": request.build_absolute_uri(upload.url),
            "headers": upload.headers,
            "upload": token,
        }
    )


@agent_api("POST")
def job_status(request, pk: int) -> JsonResponse:
    job = PrintJob.objects.get(pk=pk)
    body = _body(request)
    status = _text(body, "status", 20)
    if status == Status.PRINTING:
        raise Refused(
            403, "Only a person can start a print, and mark it Printing in the dashboard."
        )
    if status not in AGENT_MAY_SET:
        raise Refused(400, f"status must be one of: {', '.join(AGENT_MAY_SET)}.")

    if job.status != status:  # the same report again, after a lost reply, changes nothing
        details = {
            "printer_name": _text(body, "printer_name", 80),
            "note": _text(body, "error", 1000),
        }
        if status == Status.SLICED:
            details["sliced_from"] = _text(body, "stl_file", 255)
            upload = check_upload(_text(body, "upload", 2000), KINDS["gcode"])
            details["gcode_file"] = upload.keep()
        job = set_job_status(pk, status, **details)
    return JsonResponse({"id": job.pk, "status": job.status})
