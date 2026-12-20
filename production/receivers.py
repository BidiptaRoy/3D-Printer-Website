"""Every paid order line gets a print job, with its print file if there is one already."""

from django.dispatch import receiver

from figurines.models import CustomRequest
from figurines.signals import ready_to_print
from orders.models import Order
from payments.signals import payment_received

from .models import PrintJob


@receiver(payment_received)
def queue_catalog_order(sender, order: Order, **kwargs):
    if order.kind != Order.Kind.CATALOG:
        return
    PrintJob.objects.bulk_create(
        PrintJob(order_item=item, stl_file=item.variant.print_file.name if item.variant else "")
        for item in order.items.select_related("variant")
    )


@receiver(ready_to_print)
def queue_custom_figurine(sender, custom_request: CustomRequest, **kwargs):
    PrintJob.objects.create(
        order_item=custom_request.order.items.get(), stl_file=custom_request.model_file.name
    )
