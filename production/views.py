"""The staff dashboard. Served under the secret admin path, for staff only (production/urls.py)."""

import datetime
from pathlib import PurePosixPath

from django.contrib import admin, messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from core.csp import allow_model_viewer
from favors.models import QuoteRequest
from figurines.models import CustomRequest
from notifications.emails import resend
from notifications.models import EmailLog
from orders.models import Order
from orders.services import InvalidTransition

from . import services
from .forms import FigurineFilesForm, JobDetailsForm, MoveJobForm, MoveOrderForm, PrintFileForm
from .models import PrintJob

# Unpaid requests older than this are abandoned; they stay in the admin.
UNPAID_FOR = datetime.timedelta(days=14)
RECENTLY_SHIPPED = 10


def _page(request, template: str, title: str, **context):
    return render(
        request,
        f"production/{template}.html",
        {
            **admin.site.each_context(request),
            "title": title,
            "new_quotes": QuoteRequest.objects.filter(status=QuoteRequest.Status.NEW).count(),
            "unsent_emails": EmailLog.objects.unsent().count(),
            **context,
        },
    )


def _columns(statuses, cards) -> list[tuple[str, list]]:
    """Cards grouped by status, as (heading, cards)."""
    by_status = {status: [] for status in statuses}
    for card in cards:
        by_status[card.status].append(card)
    return [(status.label, by_status[status]) for status in statuses]


# ---------- Board ----------


@require_GET
def board(request):
    Custom, Job = CustomRequest.Status, PrintJob.Status

    requests = CustomRequest.objects.select_related("order")
    open_statuses = [s for s in Custom if s not in (Custom.SHIPPED, Custom.CANCELLED)]
    open_requests = requests.filter(status__in=open_statuses).exclude(
        status=Custom.AWAITING_DEPOSIT, created_at__lt=timezone.now() - UNPAID_FOR
    )
    shipped_requests = requests.filter(status=Custom.SHIPPED).order_by("-order__shipped_at")

    jobs = (
        PrintJob.objects.select_related("order_item__order")
        .exclude(order_item__order__status=Order.Status.CANCELLED)
        # Finished prints leave the board when their order ships.
        .exclude(status=Job.DONE, order_item__order__status=Order.Status.SHIPPED)
    )

    catalog = Order.objects.filter(kind=Order.Kind.CATALOG).prefetch_related("items")
    open_orders = [Order.Status.RECEIVED, Order.Status.PRINTING]
    shipped_orders = catalog.filter(status=Order.Status.SHIPPED).order_by("-shipped_at")

    return _page(
        request,
        "board",
        "Production",
        attention=Order.objects.exclude(attention=""),
        custom_columns=[
            *_columns(open_statuses, open_requests),
            ("Shipped lately", shipped_requests[:RECENTLY_SHIPPED]),
        ],
        job_columns=_columns(Job, jobs),
        order_columns=[
            *_columns(open_orders, catalog.filter(status__in=open_orders).order_by("created_at")),
            ("Shipped lately", shipped_orders[:RECENTLY_SHIPPED]),
        ],
    )


# ---------- One order ----------


@allow_model_viewer
@require_GET
def order(request, pk: int):
    order = get_object_or_404(Order.objects.select_related("custom_request"), pk=pk)
    custom = getattr(order, "custom_request", None)
    moves = services.next_statuses(order)
    return _page(
        request,
        "order",
        f"Order {order.reference}",
        order=order,
        custom=custom,
        items=order.items.all(),
        payments=order.payments.all(),
        jobs=PrintJob.objects.filter(order_item__order=order).select_related("order_item"),
        moves=[move for move in moves if move[0] not in ("shipped", "cancelled")],
        can_ship="shipped" in dict(moves),
        can_cancel="cancelled" in dict(moves),
        move_form=MoveOrderForm(
            order=order,
            initial={"carrier": order.carrier, "tracking_number": order.tracking_number},
        ),
        files_form=FigurineFilesForm() if custom else None,
    )


@require_POST
def move_order(request, pk: int):
    order = get_object_or_404(Order, pk=pk)
    form = MoveOrderForm(request.POST, order=order)
    if not form.is_valid():
        messages.error(request, "That step isn't available any more. Here's the order as it is.")
        return redirect("production:order", pk=pk)
    data = form.cleaned_data
    try:
        services.move_order(
            order,
            data["status"],
            carrier=data["carrier"],
            tracking_number=data["tracking_number"],
        )
    except InvalidTransition as error:
        messages.error(request, str(error))
    else:
        label = dict(form.fields["status"].choices)[data["status"]]
        messages.success(request, f"Order {order.reference} is now {label}.")
    return redirect("production:order", pk=pk)


@require_POST
def figurine_files(request, pk: int):
    order = get_object_or_404(Order, pk=pk, kind=Order.Kind.CUSTOM)
    form = FigurineFilesForm(request.POST)
    if not form.is_valid():
        return _form_errors(request, form, "production:order", pk)
    uploads = {name: upload for name, upload in form.cleaned_data.items() if upload}
    if not uploads:
        messages.error(request, "Choose a file first.")
        return redirect("production:order", pk=pk)
    try:
        services.attach_figurine_files(
            order,
            **{name: uploads[name].keep() if name in uploads else "" for name in form.fields},
        )
    except InvalidTransition as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Saved. The customer isn't told until you move the order on.")
    return redirect("production:order", pk=pk)


@require_POST
@transaction.atomic
def clear_attention(request, pk: int):
    """Only what was on the page: a note added meanwhile stays."""
    order = get_object_or_404(Order.objects.select_for_update(), pk=pk)
    # By words: browsers change the line endings in a form.
    if request.POST.get("attention", "").split() == order.attention.split():
        order.attention = ""
        order.save(update_fields=["attention", "updated_at"])
    else:
        messages.warning(request, "Something new came in. Please look at it first.")
    return redirect("production:order", pk=pk)


# ---------- Print jobs ----------


def job(request, pk: int):
    job = get_object_or_404(PrintJob.objects.select_related("order_item__order"), pk=pk)
    form = JobDetailsForm(request.POST or None, instance=job)
    if request.method == "POST" and form.is_valid():
        # Only these two, so a status the print agent sets meanwhile isn't overwritten.
        job.save(update_fields=[*form.fields, "updated_at"])
        messages.success(request, "Saved.")
        return redirect("production:job", pk=pk)
    return _page(
        request,
        "job",
        f"Print job #{job.pk}",
        job=job,
        form=form,
        file_form=PrintFileForm(),
        moves=MoveJobForm(job=job).fields["status"].choices,
    )


@require_POST
def move_job(request, pk: int):
    job = get_object_or_404(PrintJob, pk=pk)
    form = MoveJobForm(request.POST, job=job)
    if not form.is_valid():
        messages.error(request, f"Job #{pk} has moved on. Here's where it is now.")
        return redirect("production:board")
    try:
        job = services.set_job_status(pk, form.cleaned_data["status"])
    except InvalidTransition as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Job #{pk} is now {job.get_status_display()}.")
    return redirect("production:board")


@require_POST
def print_file(request, pk: int):
    get_object_or_404(PrintJob, pk=pk)
    form = PrintFileForm(request.POST)
    if not form.is_valid():
        return _form_errors(request, form, "production:job", pk)
    try:
        services.set_print_file(pk, form.cleaned_data["stl_file"].keep())
    except InvalidTransition as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "Saved. The job is in the queue.")
    return redirect("production:job", pk=pk)


def _form_errors(request, form, view: str, pk: int):
    for errors in form.errors.values():
        messages.error(request, " ".join(errors))
    return redirect(view, pk=pk)


# ---------- Downloads ----------
# Links to private files work for a few minutes only, so each click makes a fresh one.


@require_GET
def figurine_file(request, pk: int, which: str):
    custom = get_object_or_404(CustomRequest.objects.select_related("order"), order_id=pk)
    files = {"print": custom.model_file, "preview": custom.preview_glb}
    return _download(files.get(which), f"{custom.order.reference}-{custom.size}cm")


@require_GET
def job_file(request, pk: int, which: str):
    job = get_object_or_404(PrintJob.objects.select_related("order_item__order"), pk=pk)
    files = {"print": job.stl_file, "sliced": job.gcode_file}
    return _download(files.get(which), f"{job.order.reference}-job{job.pk}")


def _download(file, name: str):
    if not file:
        raise Http404
    return redirect(file.storage.download_url(file.name, name + PurePosixPath(file.name).suffix))


# ---------- Quotes and emails ----------


@require_GET
def quotes(request):
    waiting = QuoteRequest.objects.exclude(status=QuoteRequest.Status.CLOSED)
    return _page(request, "quotes", "Quote requests", quotes=waiting.order_by("event_date", "pk"))


@require_GET
def emails(request):
    unsent = EmailLog.objects.unsent()[:100]
    return _page(
        request,
        "emails",
        "Emails that didn't go out",
        emails=unsent,
        over_quota=any(email.over_quota for email in unsent),
    )


@require_POST
def resend_email(request, pk: int):
    email = get_object_or_404(EmailLog, pk=pk)
    if resend(email) or email.status == EmailLog.Status.SENT:
        messages.success(request, f"Sent to {email.to}.")
    else:
        messages.error(request, f"The email to {email.to} still didn't go out.")
    return redirect("production:emails")
