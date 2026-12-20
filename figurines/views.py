from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from core.models import StoreSettings
from core.ratelimit import rate_limit
from orders.models import Order
from orders.views import send_to_payment

from .forms import ChangesForm, CustomFigurineForm
from .modeling import refresh_model_task
from .models import CustomRequest
from .services import (
    NotAllowed,
    approve_preview,
    create_custom_request,
    request_changes,
    revisions_left,
)

Status = CustomRequest.Status
STEPS = [
    Status.RECEIVED,
    Status.MODELING,
    Status.PREVIEW_READY,
    Status.APPROVED,
    Status.PRINTING,
    Status.SHIPPED,
]


@never_cache
@rate_limit("custom-order", limit=20, period=3600)
def new_figurine(request):
    form = CustomFigurineForm(request.POST or None, request=request)
    if request.method == "POST" and form.is_valid():
        custom_request = create_custom_request(form.customer, form.save_photos())
        return send_to_payment(request, custom_request.order)
    return render(request, "figurines/new.html", {"form": form, "store": StoreSettings.load()})


def status_context(custom_request: CustomRequest) -> dict:
    """What the order page (orders.views.status) adds for a custom figurine."""
    status = custom_request.status
    reached = STEPS.index(status) if status in STEPS else -1
    store = StoreSettings.load()
    return {
        "custom": custom_request,
        "steps": [
            {"label": step.label, "done": number <= reached, "current": number == reached}
            for number, step in enumerate(STEPS)
        ],
        "can_decide": status == Status.PREVIEW_READY,
        "revisions_left": revisions_left(custom_request),
        "max_revisions": store.max_revisions,
        "changes_form": ChangesForm(),
        "poll": custom_request.ai_status == CustomRequest.AIStatus.RUNNING,
    }


def _custom_order(token: str) -> Order:
    return get_object_or_404(
        Order.objects.select_related("custom_request"), token=token, kind=Order.Kind.CUSTOM
    )


@require_POST
@rate_limit("preview-decision", limit=30, period=3600)
def approve(request, token: str):
    order = _custom_order(token)
    try:
        approve_preview(order, seen=request.POST.get("preview", ""))
    except NotAllowed as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Preview approved. Thank you!")
    return redirect(order)


@require_POST
@rate_limit("preview-decision", limit=30, period=3600)
def changes(request, token: str):
    order = _custom_order(token)
    form = ChangesForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Tell us what to change (up to 2,000 characters).")
        return redirect(order)
    try:
        request_changes(order, form.cleaned_data["comment"])
    except NotAllowed as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Got it. We'll send you a new preview by email.")
    return redirect(order)


@never_cache
@require_GET
def status_json(request, token: str):
    """Polled every 10 seconds by the order page, only while a photo-to-model task is running.
    Asking is also what moves the task along (figurines/modeling)."""
    custom_request = _custom_order(token).custom_request
    refresh_model_task(custom_request)
    return JsonResponse({"status": custom_request.status, "ai_status": custom_request.ai_status})
