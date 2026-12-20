"""Print jobs, and moving orders from the dashboard.

A print job never starts a print. PRINTING records that a person checked the plate and pressed
Start on the printer.
"""

from django.db import transaction
from django.utils import timezone

from figurines import services as figurines
from figurines.models import CustomRequest
from orders import services as orders
from orders.models import Order
from orders.services import InvalidTransition

from .models import PrintJob

Status = PrintJob.Status

# Slicing and uploading can be skipped: a job can also be sliced and started by hand.
NEXT = {
    Status.QUEUED: {Status.SLICED, Status.UPLOADED, Status.PRINTING, Status.FAILED},
    Status.SLICED: {Status.UPLOADED, Status.PRINTING, Status.FAILED, Status.QUEUED},
    Status.UPLOADED: {Status.PRINTING, Status.FAILED, Status.QUEUED},
    Status.PRINTING: {Status.DONE, Status.FAILED},
    Status.DONE: {Status.QUEUED},  # print it again
    Status.FAILED: {Status.QUEUED},
}
REACHED_AT = {
    Status.SLICED: "sliced_at",
    Status.UPLOADED: "uploaded_at",
    Status.PRINTING: "started_at",
    Status.DONE: "finished_at",
    Status.FAILED: "finished_at",
}


def lock_job(pk: int) -> PrintJob:
    """The job with its row and its order's locked, the order first like everywhere else."""
    order_id = PrintJob.objects.values_list("order_item__order_id", flat=True).get(pk=pk)
    order = Order.objects.select_for_update().get(pk=order_id)
    job = PrintJob.objects.select_for_update(of=("self",)).select_related("order_item").get(pk=pk)
    job.order_item.order = order
    return job


@transaction.atomic
def set_job_status(
    pk: int,
    status: str,
    *,
    gcode_file: str = "",
    sliced_from: str | None = None,
    printer_name: str = "",
    note: str = "",
) -> PrintJob:
    """Move a print job. Starting the first one also marks the order Printing, which emails the
    customer. `sliced_from` is the print file the sliced one was made from. Raises
    InvalidTransition."""
    job = lock_job(pk)
    if status not in NEXT[job.status]:
        raise InvalidTransition(
            f"This job is {job.get_status_display()}; it can't become {Status(status).label}."
        )
    if job.order.status == Order.Status.CANCELLED:
        raise InvalidTransition("This order was cancelled.")
    if sliced_from is not None and sliced_from != job.stl_file.name:
        raise InvalidTransition("The print file was replaced meanwhile. Slice the new one.")
    if status == Status.QUEUED:
        _start_over(job)
    job.status = status
    if field := REACHED_AT.get(status):
        setattr(job, field, timezone.now())
    if gcode_file:
        job.gcode_file = gcode_file
    if printer_name:
        job.printer_name = printer_name
    if note:
        job.notes = f"{job.notes}\n{note}".strip()
    job.save()
    if status == Status.PRINTING:
        _order_is_printing(job.order)
    return job


def _start_over(job: PrintJob) -> None:
    job.gcode_file = ""
    for field in set(REACHED_AT.values()):
        setattr(job, field, None)


def _order_is_printing(order: Order) -> None:
    if order.kind == Order.Kind.CUSTOM:
        if order.custom_request.status == CustomRequest.Status.APPROVED:
            figurines.set_status(order, CustomRequest.Status.PRINTING)
    elif order.status == Order.Status.RECEIVED:
        orders.set_status(order, Order.Status.PRINTING)


@transaction.atomic
def set_print_file(pk: int, key: str) -> PrintJob:
    """Give a job its file, or another one. Whatever was sliced from the old file is out of date,
    so the job goes back in the queue."""
    job = lock_job(pk)
    if job.status == Status.PRINTING:
        raise InvalidTransition("This job is printing. Mark it Done or Failed first.")
    _start_over(job)
    job.stl_file, job.status = key, Status.QUEUED
    job.save()
    return job


@transaction.atomic
def attach_figurine_files(order: Order, *, model_file: str, preview_glb: str) -> None:
    """Files for a custom request. A new print file also goes to its unfinished print job."""
    figurines.attach_files(order, model_file=model_file, preview_glb=preview_glb)
    if model_file:
        unfinished = PrintJob.objects.filter(order_item__order=order).exclude(status=Status.DONE)
        for pk in unfinished.values_list("pk", flat=True):
            set_print_file(pk, model_file)


# ---------- Orders ----------


def next_statuses(order: Order) -> list[tuple[str, str]]:
    """Where staff can take this order, in order, as (value, label)."""
    if order.kind == Order.Kind.CUSTOM:
        statuses, allowed = CustomRequest.Status, figurines.NEXT[order.custom_request.status]
    else:
        statuses, allowed = Order.Status, orders.NEXT[order.status]
    return [(status.value, status.label) for status in statuses if status in allowed]


def move_order(order: Order, status: str, **tracking) -> None:
    """Raises InvalidTransition."""
    service = figurines if order.kind == Order.Kind.CUSTOM else orders
    service.set_status(order, status, **tracking)
