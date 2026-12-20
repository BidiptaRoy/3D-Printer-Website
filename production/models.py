from django.db import models

from orders.models import OrderItem
from uploads.storage import private_storage


class PrintJob(models.Model):
    """One thing to print. Made when an order line is paid for (production/receivers.py)."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        SLICED = "sliced", "Sliced"
        UPLOADED = "uploaded", "On the printer"
        PRINTING = "printing", "Printing"
        DONE = "done", "Done"
        FAILED = "failed", "Failed"

    order_item = models.ForeignKey(OrderItem, on_delete=models.CASCADE, related_name="print_jobs")
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True
    )
    # An .stl or .3mf. Blank until there is one: the job waits in the queue without it.
    stl_file = models.FileField("print file", storage=private_storage, blank=True, max_length=255)
    gcode_file = models.FileField(
        "sliced file", storage=private_storage, blank=True, max_length=255
    )
    printer_name = models.CharField(max_length=80, blank=True)
    notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    sliced_at = models.DateTimeField(null=True, blank=True)
    uploaded_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "pk"]

    def __str__(self) -> str:
        return f"#{self.pk} {self.order_item}"

    @property
    def order(self):
        return self.order_item.order
