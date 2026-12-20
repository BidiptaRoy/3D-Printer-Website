"""The staff dashboard, and the print jobs behind it."""

import struct

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.urls import reverse
from django_otp.plugins.otp_totp.models import TOTPDevice

from favors.models import QuoteRequest
from figurines.models import CustomRequest
from figurines.services import set_status as set_figurine_status
from notifications.models import EmailLog
from orders.models import Order, PaymentKind
from orders.services import InvalidTransition
from orders.services import set_status as set_order_status
from payments.models import Payment
from payments.tests.helpers import pay_checkout
from production.models import PrintJob
from production.services import set_job_status, set_print_file
from production.urls import urlpatterns
from uploads.tests.helpers import send_file

pytestmark = pytest.mark.django_db

Custom, Job = CustomRequest.Status, PrintJob.Status
STL = b"solid cat\nendsolid cat\n"
GLB = b"glTF" + struct.pack("<II", 2, 100) + b"\x00" * 88
BOARD = reverse("production:board")


def url(name, *args) -> str:
    return reverse(f"production:{name}", args=args)


def pay(client, order, kind) -> None:
    payment = Payment.objects.create(
        order=order, kind=kind, amount=order.amount_for(kind), checkout_id=f"cs_{kind}_{order.pk}"
    )
    assert pay_checkout(client, payment).status_code == 200


@pytest.fixture
def job(client, make_order) -> PrintJob:
    """A paid shop order's print job."""
    order = make_order()
    order.items.get().variant.__class__.objects.update(print_file="print-files/cat.stl")
    pay(client, order, PaymentKind.FULL)
    return PrintJob.objects.get()


# ---------- Who gets in ----------


@pytest.mark.parametrize("pattern", urlpatterns, ids=lambda pattern: pattern.name)
def test_every_page_is_for_staff_only(client, pattern):
    args = [1] * ("pk" in pattern.pattern.converters) + ["x"] * (
        "which" in pattern.pattern.converters
    )
    page = url(pattern.name, *args)
    customer = get_user_model().objects.create_user("customer", password="x")
    # Staff who gave only their password, with an authenticator app set up and without one.
    enrolled = get_user_model().objects.create_superuser("enrolled", password="x")
    TOTPDevice.objects.create(user=enrolled, name="App", confirmed=True)
    new = get_user_model().objects.create_superuser("new", password="x")

    for visitor in (None, customer, enrolled, new):
        if visitor:
            client.force_login(visitor)
        for method in (client.get, client.post):
            response = method(page)
            assert response.status_code == 302
            assert response.url.startswith(reverse("admin:login"))


# ---------- Print jobs ----------


def test_paying_for_a_shop_order_queues_its_print_jobs(job):
    assert (job.status, job.stl_file.name) == (Job.QUEUED, "print-files/cat.stl")
    assert str(job.order_item) == "2 × Tiny cat (Small, Black)"


def test_a_custom_figurine_is_queued_once_its_balance_is_paid(client, make_custom):
    order = make_custom().order
    pay(client, order, PaymentKind.DEPOSIT)
    assert not PrintJob.objects.exists()

    CustomRequest.objects.update(status=Custom.APPROVED, model_file="print-files/biscuit.3mf")
    pay(client, Order.objects.get(), PaymentKind.BALANCE)

    assert PrintJob.objects.get().stl_file.name == "print-files/biscuit.3mf"


def test_starting_the_first_print_moves_the_order_and_emails_the_customer(
    client, product, make_order, django_capture_on_commit_callbacks
):
    order = make_order()
    order.items.create(name="Spare", unit_price=1)
    pay(client, order, PaymentKind.FULL)
    first, second = PrintJob.objects.all()

    with django_capture_on_commit_callbacks(execute=True):
        set_job_status(first.pk, Job.PRINTING)
        set_job_status(second.pk, Job.PRINTING)

    order.refresh_from_db()
    assert order.status == Order.Status.PRINTING
    assert len(mail.outbox) == 1
    assert PrintJob.objects.filter(started_at__isnull=False).count() == 2


def test_starting_a_custom_print_moves_the_request_too(client, make_custom):
    custom = make_custom(Custom.APPROVED)
    pay(client, custom.order, PaymentKind.BALANCE)

    set_job_status(PrintJob.objects.get().pk, Job.PRINTING)

    custom.refresh_from_db()
    assert (custom.status, custom.order.status) == (Custom.PRINTING, Order.Status.PRINTING)


@pytest.mark.parametrize(
    ("start", "to"),
    [
        (Job.QUEUED, Job.DONE),
        (Job.PRINTING, Job.QUEUED),
        (Job.PRINTING, Job.UPLOADED),
        (Job.DONE, Job.PRINTING),
        (Job.FAILED, Job.PRINTING),
    ],
)
def test_impossible_job_moves_are_refused(job, start, to):
    PrintJob.objects.update(status=start)

    with pytest.raises(InvalidTransition):
        set_job_status(job.pk, to)


def test_a_cancelled_orders_job_cannot_be_printed(client, job):
    set_order_status(job.order, Order.Status.CANCELLED)

    with pytest.raises(InvalidTransition, match="cancelled"):
        set_job_status(job.pk, Job.PRINTING)


def test_a_failed_print_starts_over(job):
    set_job_status(job.pk, Job.SLICED, gcode_file="gcode/cat.gcode")
    set_job_status(job.pk, Job.PRINTING)
    set_job_status(job.pk, Job.FAILED)

    job = set_job_status(job.pk, Job.QUEUED)

    assert (job.gcode_file.name, job.sliced_at, job.started_at, job.finished_at) == (
        "",
        None,
        None,
        None,
    )


def test_a_new_print_file_makes_what_was_sliced_out_of_date(job):
    set_job_status(job.pk, Job.SLICED, gcode_file="gcode/cat.gcode")

    job = set_print_file(job.pk, "print-files/fixed.stl")

    assert (job.status, job.gcode_file.name) == (Job.QUEUED, "")
    set_job_status(job.pk, Job.PRINTING)
    with pytest.raises(InvalidTransition):
        set_print_file(job.pk, "print-files/too-late.stl")


# ---------- The pages ----------


def test_the_board_shows_open_work(admin_client, job, make_custom, django_assert_max_num_queries):
    for status in Custom:
        make_custom(status, name=f"Customer {status.label}")
    Order.objects.filter(pk=job.order.pk).update(attention="2026-01-01: Money arrived twice.")

    with django_assert_max_num_queries(20):  # however many cards there are
        content = admin_client.get(BOARD).content.decode()

    for status in Custom:
        assert (f"Customer {status.label}" in content) == (status != Custom.CANCELLED)
    assert "2 × Tiny cat (Small, Black)" in content
    assert "Money arrived twice." in content


def test_a_figurine_from_files_to_shipped_in_the_dashboard(
    admin_client, make_custom, django_capture_on_commit_callbacks
):
    custom = make_custom(Custom.MODELING)
    order = custom.order
    page = url("order", order.pk)
    assert "He has one white paw." in admin_client.get(page).content.decode()

    response = admin_client.post(
        url("move_order", order.pk), {"status": "preview_ready"}, follow=True
    )
    assert "Upload the 3D preview" in response.content.decode()

    files = {
        "model_file": send_file(admin_client, "print-file", "cat.stl", STL),
        "preview_glb": send_file(admin_client, "preview", "cat.glb", GLB),
    }
    admin_client.post(url("figurine_files", order.pk), files)
    with django_capture_on_commit_callbacks(execute=True):
        admin_client.post(url("move_order", order.pk), {"status": "preview_ready"})
    custom.refresh_from_db()
    assert custom.status == Custom.PREVIEW_READY
    assert "preview is ready" in mail.outbox[0].subject

    CustomRequest.objects.update(status=Custom.APPROVED)
    pay(admin_client, Order.objects.get(), PaymentKind.BALANCE)
    job = PrintJob.objects.get()
    assert job.stl_file.name == custom.model_file.name
    admin_client.post(url("move_job", job.pk), {"status": "printing"})
    tracking = {"status": "shipped", "carrier": "usps", "tracking_number": "9400 1"}
    admin_client.post(url("move_order", order.pk), tracking)

    order.refresh_from_db()
    assert (order.status, order.tracking_number) == (Order.Status.SHIPPED, "94001")
    assert admin_client.get(page).status_code == 200


def test_a_print_file_added_after_paying_reaches_the_job(admin_client, make_custom):
    order = make_custom(Custom.APPROVED).order
    pay(admin_client, order, PaymentKind.BALANCE)
    assert "No print file yet" in admin_client.get(BOARD).content.decode()

    token = send_file(admin_client, "print-file", "cat.stl", STL)
    admin_client.post(url("figurine_files", order.pk), {"model_file": token})

    job = PrintJob.objects.get()
    assert job.stl_file.read() == STL


def test_the_job_page(admin_client, job):
    page = url("job", job.pk)
    admin_client.post(page, {"printer_name": "K2", "notes": "Use brim."})
    admin_client.post(
        url("print_file", job.pk), {"stl_file": send_file(admin_client, "print-file", "b.stl", STL)}
    )

    content = admin_client.get(page).content.decode()

    assert "K2" in content
    assert "Use brim." in content
    download = admin_client.get(url("job_file", job.pk, "print"), follow=True)
    assert b"".join(download.streaming_content) == STL
    assert f"{job.order.reference}-job{job.pk}.stl" in download["Content-Disposition"]
    assert admin_client.get(url("job_file", job.pk, "sliced")).status_code == 404
    assert admin_client.get(url("job_file", job.pk, "other")).status_code == 404


def test_a_stale_button_says_so(admin_client, job):
    set_job_status(job.pk, Job.PRINTING)

    response = admin_client.post(url("move_job", job.pk), {"status": "sliced"}, follow=True)

    assert "has moved on" in response.content.decode()


def test_a_note_to_check_is_cleared_only_if_it_was_seen(admin_client, make_order):
    order = make_order()
    order.flag("First problem.")
    order.flag("Second problem.")
    order.save()
    clear = url("clear_attention", order.pk)

    admin_client.post(clear, {"attention": "First problem."})
    order.refresh_from_db()
    assert order.attention

    admin_client.post(clear, {"attention": order.attention.replace("\n", "\r\n")})
    order.refresh_from_db()
    assert order.attention == ""


def test_quotes_are_listed_until_closed(admin_client):
    details = {"email": "s@example.com", "event_date": "2030-01-01", "item_type": "other"}
    QuoteRequest.objects.create(name="Open", quantity=5, names=["Ana", "Bo"], **details)
    QuoteRequest.objects.create(name="Finished", quantity=5, status="closed", **details)

    content = admin_client.get(url("quotes")).content.decode()

    assert "for Open" in content
    assert "Ana, Bo" in content
    assert "Finished" not in content
    assert "Quotes (1 new)" in content


def test_failed_emails_can_be_sent_again(admin_client):
    failed = EmailLog.objects.create(
        to="pat@example.com",
        template="order_received",
        subject="We've got your order",
        body="Hi",
        status=EmailLog.Status.FAILED,
        error="daily_quota_exceeded: You have reached your daily quota.",
    )
    page = url("emails")
    content = admin_client.get(page).content.decode()
    assert "sending limit was reached" in content
    assert "pat@example.com" in content

    response = admin_client.post(url("resend_email", failed.pk), follow=True)

    assert "Every email went out." in response.content.decode()
    assert [message.to for message in mail.outbox] == [["pat@example.com"]]


def test_the_owners_emails_link_to_the_dashboard(
    client, make_order, django_capture_on_commit_callbacks
):
    order = make_order()
    with django_capture_on_commit_callbacks(execute=True):
        pay(client, order, PaymentKind.FULL)

    [to_owner] = [message for message in mail.outbox if message.to == ["owner@example.com"]]
    assert url("order", order.pk) in to_owner.body


def test_a_cancelled_figurine_leaves_the_board(admin_client, make_custom):
    order = make_custom(Custom.APPROVED, name="Leaving").order
    pay(admin_client, order, PaymentKind.BALANCE)

    set_figurine_status(order, Custom.CANCELLED)

    assert order.reference not in admin_client.get(BOARD).content.decode()
