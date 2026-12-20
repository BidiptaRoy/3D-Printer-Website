import pytest
from django.urls import reverse

from orders.cart import SESSION_KEY
from orders.models import Order
from orders.services import InvalidTransition, set_status
from orders.views import PAYING_KEY

pytestmark = pytest.mark.django_db

S = Order.Status


def page(client, order, query="") -> str:
    return client.get(order.get_absolute_url() + query).content.decode()


def test_the_page_needs_the_exact_secret_link(client, make_order):
    order = make_order()

    assert order.reference in page(client, order)
    assert len(order.token) >= 43
    assert client.get(reverse("orders:status", args=[order.reference])).status_code == 404
    assert client.get(reverse("orders:status", args=[order.token[:-1]])).status_code == 404
    assert "no-store" in client.get(order.get_absolute_url())["Cache-Control"]


def test_an_unpaid_order_offers_to_pay(client, make_order):
    content = page(client, make_order())

    assert "Pay $45.25" in content
    assert "once you've paid" in content  # nothing has been emailed yet


def test_coming_back_from_stripe_never_marks_it_paid(client, make_order):
    order = make_order()

    content = page(client, order, "?paid=1")

    assert "confirming your payment" in content
    assert "Pay $45.25" not in content  # don't invite a second payment
    assert 'http-equiv="refresh" content="4;url=?paid=2"' in content
    order.refresh_from_db()
    assert order.status == S.PENDING


def test_it_stops_reloading_after_a_while(client, make_order):
    content = page(client, make_order(), "?paid=6")

    assert "http-equiv" not in content
    assert "don't need to pay again" in content


def test_the_cart_is_emptied_only_after_paying(client, make_order):
    order = make_order()
    session = client.session
    session[SESSION_KEY] = {"1": 2}
    session[PAYING_KEY] = order.pk
    session.save()

    page(client, order)  # came back without paying
    assert client.session[SESSION_KEY] == {"1": 2}
    page(client, order, "?paid=1")
    assert client.session[SESSION_KEY] == {}


# ---------- Moving a catalog order along ----------


def test_a_catalog_order_from_received_to_shipped(
    client, make_order, mailoutbox, django_capture_on_commit_callbacks
):
    order = make_order()
    Order.objects.update(status=S.RECEIVED)

    with django_capture_on_commit_callbacks(execute=True):
        set_status(order, S.PRINTING)
        order = set_status(order, S.SHIPPED, carrier="usps", tracking_number="9400 1118 99")

    assert order.tracking_number == "9400111899"
    assert order.shipped_at is not None
    printing, shipped = mailoutbox
    assert printing.to == shipped.to == ["pat@example.com"]
    link = "https://tools.usps.com/go/TrackConfirmAction?tLabels=9400111899"
    assert link in shipped.body
    assert link in page(client, order)


def test_shipping_needs_a_tracking_number(make_order):
    order = make_order()
    Order.objects.update(status=S.RECEIVED)

    for details in ({}, {"carrier": "usps"}, {"tracking_number": "1"}):
        with pytest.raises(InvalidTransition, match="tracking number"):
            set_status(order, S.SHIPPED, **details)
    order.refresh_from_db()
    assert order.status == S.RECEIVED


@pytest.mark.parametrize(
    ("start", "to"),
    [
        (S.PENDING, S.RECEIVED),  # only a payment does this
        (S.PENDING, S.SHIPPED),
        (S.SHIPPED, S.RECEIVED),
        (S.SHIPPED, S.CANCELLED),
        (S.CANCELLED, S.RECEIVED),
    ],
)
def test_impossible_moves_are_refused(make_order, start, to):
    order = make_order()
    Order.objects.update(status=start)

    with pytest.raises(InvalidTransition):
        set_status(order, to, carrier="usps", tracking_number="1")


def test_a_failing_email_never_undoes_a_status_change(
    make_order, monkeypatch, django_capture_on_commit_callbacks
):
    def broken(self, *args, **kwargs):
        raise OSError("mail server on fire")

    monkeypatch.setattr("django.core.mail.EmailMultiAlternatives.send", broken)
    order = make_order()
    Order.objects.update(status=S.RECEIVED)

    with django_capture_on_commit_callbacks(execute=True):
        set_status(order, S.PRINTING)

    order.refresh_from_db()
    assert order.status == S.PRINTING
