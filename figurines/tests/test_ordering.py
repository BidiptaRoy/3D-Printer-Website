"""Placing a custom order: the form, the price, the deposit and the balance."""

from decimal import Decimal

import pytest
from django.core import mail
from django.urls import reverse

from conftest import CUSTOMER, TURNSTILE_PASS
from core.models import StoreSettings
from core.turnstile import TOKEN_FIELD
from figurines.models import CustomRequest, FigurineSize
from figurines.services import approve_preview
from orders.models import Order, PaymentKind
from payments.models import Payment
from payments.tests.helpers import pay_checkout
from uploads.kinds import KINDS
from uploads.services import start_upload

pytestmark = pytest.mark.django_db

NEW = reverse("figurines:new")
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 300
Status = CustomRequest.Status


def uploaded_photo(client, name="me.jpg") -> str:
    """Send a photo the way the browser does, and return the token the form posts."""
    upload, token = start_upload(KINDS["photo"], name, len(JPEG))
    assert client.put(upload.url, JPEG, content_type="image/jpeg").status_code == 200
    return token


def order_form(client, photo_count=1, **changes) -> dict:
    return {
        **CUSTOMER,
        TOKEN_FIELD: TURNSTILE_PASS,
        "photos": [uploaded_photo(client) for _ in range(photo_count)],
        "size": FigurineSize.objects.get(height_cm=8).pk,
        "with_base": "on",
        "engraving_text": "Biscuit, 2026",
        "notes": "He has one white paw.",
        **changes,
    }


# ---------- The form ----------


def test_ordering_saves_the_request_and_asks_stripe_for_the_deposit(client, fake_stripe):
    response = client.post(NEW, order_form(client, photo_count=3))

    assert response.url == "https://checkout.stripe.com/cs_1"
    custom = CustomRequest.objects.get()
    assert (custom.status, custom.size, custom.engraving_text) == (
        Status.AWAITING_DEPOSIT,
        8,
        "Biscuit, 2026",
    )
    assert custom.quote == Decimal("74.00")  # 59 + 15
    order = custom.order
    assert (order.subtotal, order.shipping, order.tax) == (74, 7, Decimal("4.63"))
    # 85.63 doesn't halve evenly: the odd cent is in the deposit, and nothing is lost.
    assert order.amount_for(PaymentKind.DEPOSIT) == Decimal("42.82")
    assert order.amount_for(PaymentKind.BALANCE) == Decimal("42.81")
    charged = fake_stripe.v1.checkout.sessions.create.call_args.args[0]["line_items"]
    assert [line["price_data"]["unit_amount"] for line in charged] == [4282]
    explanation = charged[0]["price_data"]["product_data"]["description"]
    assert "total is $85.63, including shipping and sales tax" in explanation

    photos = list(custom.photos.all())
    assert len(photos) == 3
    assert photos[0].image.name.startswith("customer-photos/")
    assert photos[0].image.read() == JPEG


def test_prices_come_from_the_admin(client, fake_stripe):
    FigurineSize.objects.filter(height_cm=8).update(price="70.00")
    store = StoreSettings.load()
    store.engraved_base_price, store.deposit_percent = Decimal("20.00"), 25
    store.save()

    client.post(NEW, order_form(client, state="TX"))

    order = Order.objects.get()
    assert (order.total, order.deposit) == (Decimal("90.00"), Decimal("22.50"))  # free shipping


def test_a_plain_figurine_without_a_base(client, fake_stripe):
    client.post(NEW, order_form(client, with_base="", engraving_text=""))

    custom = CustomRequest.objects.get()
    assert (custom.quote, custom.base) == (59, False)


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"photos": []}, "photos"),
        ({"photos": ["made-up"]}, "photos"),
        ({"size": "999"}, "size"),
        ({"engraving_text": ""}, "engraving_text"),
        ({"with_base": ""}, "engraving_text"),
        ({"engraving_text": "x" * 61}, "engraving_text"),
        ({"email": ""}, "email"),
        ({TOKEN_FIELD: "wrong"}, "__all__"),
        ({"hp_reference": "I am a bot"}, "__all__"),
    ],
)
def test_bad_details_and_bots_do_not_make_an_order(client, changes, field):
    response = client.post(NEW, order_form(client, **changes))

    assert response.status_code == 200
    assert field in response.context["form"].errors
    assert not Order.objects.exists()


def test_at_most_three_photos(client):
    response = client.post(NEW, order_form(client, photo_count=4))

    assert response.context["form"].errors["photos"] == ["Add at most 3."]


def test_a_size_that_is_no_longer_offered_cannot_be_ordered(client):
    FigurineSize.objects.filter(height_cm=8).update(is_active=False)

    assert "size" in client.post(NEW, order_form(client)).context["form"].errors


def test_uploaded_photos_survive_a_mistake_elsewhere_in_the_form(client):
    form = order_form(client, email="nope")

    assert form["photos"][0] in client.post(NEW, form).content.decode()


# ---------- Deposit and balance ----------


def start_payment(client, order) -> Payment:
    client.post(reverse("orders:pay", args=[order.token]))
    return order.payments.latest("pk")


def test_deposit_then_approval_then_balance(
    client, make_custom, fake_stripe, django_capture_on_commit_callbacks
):
    custom = make_custom()
    order = custom.order

    with django_capture_on_commit_callbacks(execute=True):
        pay_checkout(client, start_payment(client, order))
    custom.refresh_from_db()
    order.refresh_from_db()
    assert (custom.status, custom.deposit_paid, custom.balance_paid) == (
        Status.RECEIVED,
        True,
        False,
    )
    assert order.status == Order.Status.RECEIVED
    assert (custom.ai_provider, custom.ai_status) == ("manual", "manual")
    assert [message.to for message in mail.outbox] == [["pat@example.com"], ["owner@example.com"]]
    assert order.get_absolute_url() in mail.outbox[0].body

    # Nothing more to pay until the preview is approved, however the customer asks.
    assert order.payment_due is None
    client.post(reverse("orders:pay", args=[order.token]))
    assert order.payments.count() == 1

    custom.preview_glb, custom.status = "previews/biscuit.glb", Status.PREVIEW_READY
    custom.save()
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        approve_preview(order, seen="previews/biscuit.glb")
    assert "$42.81" in mail.outbox[0].subject
    order = Order.objects.get()
    assert (order.payment_due, order.amount_due) == (PaymentKind.BALANCE, Decimal("42.81"))

    mail.outbox.clear()
    balance = start_payment(client, order)
    assert (balance.kind, balance.amount) == (PaymentKind.BALANCE, Decimal("42.81"))
    with django_capture_on_commit_callbacks(execute=True):
        pay_checkout(client, balance)
    custom.refresh_from_db()
    assert custom.balance_paid
    assert custom.status == Status.APPROVED  # staff start the print
    assert Payment.objects.net() == Decimal("85.63")
    assert ["paid in full" in m.subject for m in mail.outbox] == [True, False]
    assert "Ready to print" in mail.outbox[1].subject


def test_a_balance_paid_twice_is_flagged_not_lost(client, make_custom, fake_stripe):
    order = make_custom(Status.APPROVED).order
    balance = start_payment(client, order)
    pay_checkout(client, balance)
    again = Payment.objects.create(
        order=order, kind=PaymentKind.BALANCE, amount=balance.amount, checkout_id="cs_other_tab"
    )

    pay_checkout(client, again)

    order.refresh_from_db()
    assert "wasn't due" in order.attention


def test_a_model_provider_that_fails_does_not_affect_the_order(
    client, make_custom, fake_stripe, monkeypatch, django_capture_on_commit_callbacks
):
    def broken(self, custom_request):
        raise RuntimeError("Provider is down.")

    monkeypatch.setattr("figurines.modeling.manual.ManualProvider.start", broken)
    custom = make_custom()

    with django_capture_on_commit_callbacks(execute=True):
        assert pay_checkout(client, start_payment(client, custom.order)).status_code == 200

    custom.refresh_from_db()
    assert (custom.status, custom.ai_status) == (Status.RECEIVED, "failed")


def test_a_full_deposit_leaves_no_balance(make_custom, django_capture_on_commit_callbacks):
    store = StoreSettings.load()
    store.deposit_percent = 100
    store.save()
    custom = make_custom(Status.PREVIEW_READY)

    with django_capture_on_commit_callbacks(execute=True):
        approve_preview(custom.order, seen=custom.preview_glb.name)

    custom.refresh_from_db()
    assert custom.balance_paid
    assert custom.order.payment_due is None
    assert "left to pay" not in mail.outbox[0].subject
