"""From Received to Shipped: what staff and customers can do, and the order page."""

import re

import pytest
from django.core import mail
from django.urls import reverse

from core.models import StoreSettings
from figurines.modeling import ModelTask, generate_model_from_photo
from figurines.models import CustomRequest
from figurines.services import attach_files, revisions_left, set_status
from orders.models import Order
from orders.services import InvalidTransition
from orders.services import set_status as set_order_status

pytestmark = pytest.mark.django_db

Status = CustomRequest.Status
TRACKING = {"carrier": "usps", "tracking_number": "9400 1000 0000 0000 0000 00"}


# ---------- Staff ----------


def test_from_received_to_shipped(make_custom, django_capture_on_commit_callbacks):
    custom = make_custom(Status.RECEIVED)
    order = custom.order

    with django_capture_on_commit_callbacks(execute=True):
        set_status(order, Status.MODELING)
        attach_files(order, preview_glb="previews/a.glb", model_file="models/a.3mf")
        set_status(order, Status.PREVIEW_READY)
    assert [message.subject for message in mail.outbox] == [
        f"Your 3D preview is ready ({order.reference})"
    ]

    CustomRequest.objects.update(status=Status.APPROVED, balance_paid=True)
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        set_status(order, Status.PRINTING)
        set_status(order, Status.SHIPPED, **TRACKING)

    order.refresh_from_db()
    assert (order.status, order.custom_request.status) == (Order.Status.SHIPPED, Status.SHIPPED)
    assert order.shipped_at
    assert len(mail.outbox) == 2
    assert order.tracking_url in mail.outbox[1].body


def test_a_preview_is_needed_before_its_ready(make_custom):
    custom = make_custom(Status.MODELING)

    with pytest.raises(InvalidTransition, match="3D preview"):
        set_status(custom.order, Status.PREVIEW_READY)


def test_printing_waits_for_the_balance(make_custom):
    custom = make_custom(Status.APPROVED)

    with pytest.raises(InvalidTransition, match="balance isn't paid"):
        set_status(custom.order, Status.PRINTING)


def test_shipping_needs_a_tracking_number(make_custom):
    custom = make_custom(Status.PRINTING)

    with pytest.raises(InvalidTransition, match="tracking number"):
        set_status(custom.order, Status.SHIPPED)

    custom.refresh_from_db()
    assert custom.status == Status.PRINTING


@pytest.mark.parametrize(
    ("start", "to"),
    [
        (Status.AWAITING_DEPOSIT, Status.RECEIVED),  # only a payment does this
        (Status.AWAITING_DEPOSIT, Status.MODELING),
        (Status.MODELING, Status.APPROVED),
        (Status.PREVIEW_READY, Status.APPROVED),  # only the customer does this
        (Status.PREVIEW_READY, Status.PRINTING),
        (Status.APPROVED, Status.SHIPPED),
        (Status.SHIPPED, Status.PRINTING),
        (Status.CANCELLED, Status.RECEIVED),
    ],
)
def test_impossible_moves_are_refused(make_custom, start, to):
    custom = make_custom(start)

    with pytest.raises(InvalidTransition):
        set_status(custom.order, to, **TRACKING)

    custom.refresh_from_db()
    assert custom.status == start


def test_the_order_cannot_move_without_its_request(make_custom):
    with pytest.raises(InvalidTransition):
        set_order_status(make_custom(Status.RECEIVED).order, Order.Status.SHIPPED, **TRACKING)


def test_cancelling_cancels_the_order_and_stops_payment(client, make_custom):
    order = make_custom(Status.APPROVED).order

    set_status(order, Status.CANCELLED)

    order = Order.objects.get()
    assert (order.status, order.payment_due) == (Order.Status.CANCELLED, None)
    assert "was cancelled" in client.get(order.get_absolute_url()).content.decode()


def test_the_preview_is_fixed_once_approved_but_the_print_file_is_not(make_custom):
    order = make_custom(Status.APPROVED).order

    with pytest.raises(InvalidTransition):
        attach_files(order, preview_glb="previews/other.glb")
    assert attach_files(order, model_file="models/final.stl").model_file.name == "models/final.stl"


# ---------- The customer's decision ----------


def approve(client, order, seen="previews/biscuit.glb"):
    url = reverse("figurines:approve", args=[order.token])
    return client.post(url, {"preview": seen}, follow=True)


def ask_for_changes(client, order, comment="Make the paw whiter."):
    url = reverse("figurines:changes", args=[order.token])
    return client.post(url, {"comment": comment}, follow=True)


def test_approving_the_preview_asks_for_the_balance(client, make_custom):
    custom = make_custom(Status.PREVIEW_READY)

    content = approve(client, custom.order).content.decode()

    custom.refresh_from_db()
    assert custom.status == Status.APPROVED
    assert custom.approved_at
    assert "Pay $42.81" in content
    assert "Approve this preview" not in content


def test_a_preview_replaced_meanwhile_is_not_approved_by_mistake(client, make_custom):
    custom = make_custom(Status.PREVIEW_READY)
    attach_files(custom.order, preview_glb="previews/newer.glb")

    content = approve(client, custom.order, seen="previews/biscuit.glb").content.decode()

    custom.refresh_from_db()
    assert custom.status == Status.PREVIEW_READY
    assert "just updated the preview" in content


def test_changes_can_be_requested_twice_and_no_more(
    client, make_custom, django_capture_on_commit_callbacks
):
    custom = make_custom(Status.PREVIEW_READY)

    for number, comment in enumerate(["Make the paw whiter.", "Bigger ears."], start=1):
        with django_capture_on_commit_callbacks(execute=True):
            ask_for_changes(client, custom.order, comment)
        custom.refresh_from_db()
        assert (custom.status, custom.revision_count) == (Status.MODELING, number)
        assert comment in mail.outbox[-1].body
        assert mail.outbox[-1].to == ["owner@example.com"]
        set_status(custom.order, Status.PREVIEW_READY)

    page = client.get(custom.order.get_absolute_url()).content.decode()
    assert "used all 2 rounds" in page
    assert "Request changes" not in page

    content = ask_for_changes(client, custom.order, "One more thing.").content.decode()
    custom.refresh_from_db()
    assert "used all your rounds of changes" in content
    assert (custom.status, custom.revision_count) == (Status.PREVIEW_READY, 2)
    assert "Make the paw whiter." in custom.revision_notes
    assert "Bigger ears." in custom.revision_notes
    assert "One more thing." not in custom.revision_notes

    approve(client, custom.order)  # still possible
    custom.refresh_from_db()
    assert custom.status == Status.APPROVED


def test_staff_taking_a_preview_back_does_not_use_up_a_revision(make_custom):
    custom = make_custom(Status.PREVIEW_READY)

    assert revisions_left(set_status(custom.order, Status.MODELING)) == 2


def test_the_limit_is_a_setting(make_custom):
    store = StoreSettings.load()
    store.max_revisions = 0
    store.save()

    assert revisions_left(make_custom(Status.PREVIEW_READY)) == 0


@pytest.mark.parametrize("status", [s for s in Status if s != Status.PREVIEW_READY])
def test_there_is_nothing_to_decide_at_any_other_step(client, make_custom, status):
    custom = make_custom(status)

    approve(client, custom.order)
    ask_for_changes(client, custom.order)

    custom.refresh_from_db()
    assert (custom.status, custom.revision_count) == (status, 0)


def test_an_empty_comment_uses_nothing_up(client, make_custom):
    custom = make_custom(Status.PREVIEW_READY)

    ask_for_changes(client, custom.order, "  ")

    custom.refresh_from_db()
    assert custom.revision_count == 0


def test_the_links_need_the_secret_token_and_a_custom_order(client, make_order):
    for token in ("guess", make_order().token):
        for name in ("approve", "changes"):
            url = reverse(f"figurines:{name}", args=[token])
            assert client.post(url, {"comment": "Hi"}).status_code == 404
        assert client.get(reverse("figurines:status_json", args=[token])).status_code == 404


# ---------- The order page ----------


def test_a_draft_preview_is_not_shown(client, make_custom):
    custom = make_custom(Status.MODELING)
    attach_files(custom.order, preview_glb="previews/draft.glb")

    assert "<model-viewer" not in client.get(custom.order.get_absolute_url()).content.decode()

    set_status(custom.order, Status.PREVIEW_READY)
    page = client.get(custom.order.get_absolute_url()).content.decode()
    src = re.search(r'<model-viewer[^>]*src="([^"]+)"', page).group(1)
    assert "previews/draft.glb" not in src  # a signed, short-lived link


def test_the_page_polls_only_while_a_model_is_being_generated(client, make_custom, monkeypatch):
    custom = make_custom(Status.RECEIVED)
    page, poll = (
        custom.order.get_absolute_url(),
        reverse("figurines:status_json", args=[custom.order.token]),
    )
    assert "data-poll-url" not in client.get(page).content.decode()

    class FakeAI:
        name = "fake-ai"
        answers = [ModelTask("running"), RuntimeError("Network hiccup."), ModelTask("ready")]

        def start(self, custom_request):
            return ModelTask("running", "task-123")

        def check(self, custom_request):
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

    monkeypatch.setattr("figurines.modeling.get_model_provider", FakeAI)
    generate_model_from_photo(custom)
    custom.refresh_from_db()
    assert (custom.ai_provider, custom.ai_task_id, custom.ai_status) == (
        "fake-ai",
        "task-123",
        "running",
    )
    assert f'data-poll-url="{poll}"' in client.get(page).content.decode()

    answers = [client.get(poll).json() for _ in range(4)]
    # The fourth doesn't ask the provider again: FakeAI has no answer left for it.
    assert [answer["ai_status"] for answer in answers] == ["running", "running", "ready", "ready"]
    assert answers[0]["status"] == "received"
