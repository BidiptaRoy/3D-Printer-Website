import mimetypes

from django.contrib import admin
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.files.storage import storages
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.http import client_ip
from core.ratelimit import hit

from .kinds import KINDS
from .services import start_upload
from .storage import LOCAL_SALT, UPLOAD_SECONDS

# Room for a full order (3 photos) with several retries. A Turnstile token works only once and
# the form needs it, so what protects this endpoint is this limit, plus the bucket rule that
# deletes unused uploads after a day.
PUBLIC_UPLOADS_PER_HOUR = 30


def _error(message: str, status: int) -> JsonResponse:
    return JsonResponse({"error": message}, status=status)


@require_POST
def presign(request):
    """Where the browser should send a file. Posts `kind`, `filename` and `size`."""
    kind = KINDS.get(request.POST.get("kind", ""))
    is_staff = admin.site.has_permission(request)  # signed in with the second factor too
    if kind is None or (kind.staff_only and not is_staff):
        return _error("That upload isn't allowed.", 403)
    if not is_staff:
        allowed, retry_after = hit(
            f"presign:{client_ip(request)}", limit=PUBLIC_UPLOADS_PER_HOUR, period=3600
        )
        if not allowed:
            response = _error("Too many uploads. Please try again later.", 429)
            response["Retry-After"] = str(retry_after)
            return response
    size = request.POST.get("size", "")
    if not (size.isascii() and size.isdigit()):
        return _error("Send the file's size.", 400)
    try:
        upload, token = start_upload(kind, request.POST.get("filename", ""), int(size))
    except ValidationError as error:
        return _error(error.messages[0], 400)
    return JsonResponse({"url": upload.url, "headers": upload.headers, "token": token})


# ---------- Development only: LocalStorage's side of the signed addresses (uploads/urls.py) ------


@csrf_exempt  # like R2, it trusts only the signature in the address
@require_http_methods(["PUT"])
def local_put(request, token: str):
    try:
        what = signing.loads(token, salt=LOCAL_SALT, max_age=UPLOAD_SECONDS)
    except signing.BadSignature:
        return HttpResponseForbidden("Bad signature")
    body = request.read()
    if request.content_type != what["type"] or len(body) != what["size"]:
        return HttpResponseForbidden("Signature doesn't match")
    storages[what["alias"]].write(what["key"], body)
    return HttpResponse()


@require_GET
def local_get(request, token: str):
    try:
        what = signing.loads(token, salt=LOCAL_SALT, max_age=UPLOAD_SECONDS)
        file = storages[what["alias"]].open(what["key"])
    except (signing.BadSignature, FileNotFoundError) as error:
        raise Http404 from error
    filename = what.get("filename", "")
    content_type = mimetypes.guess_type(what["key"])[0] or "application/octet-stream"
    return FileResponse(
        file, as_attachment=bool(filename), filename=filename, content_type=content_type
    )
