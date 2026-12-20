import json

import pytest
from django.core import mail
from django.urls import reverse

from notifications.models import EmailLog
from orders.models import Order
from payments.models import Payment, ProcessedWebhookEvent
from payments.providers import get_provider

from .helpers import WEBHOOK, pay_checkout, send_event

# Real commits, because emails are sent on commit. The rollback option keeps the migrations' data.
pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def paying(make_order, fake_stripe):
    """An order whose customer has been sent to Stripe."""
    order = make_order()
    get_provider().start_checkout(order, "full")
    return order


# ---------- Signature ----------


def test_bad_and_missing_signatures_are_rejected(client, paying):
    payment = paying.payments.get()
    obj = {"id": payment.checkout_id, "payment_status": "paid", "amount_total": 4525}

    forged = send_event(client, "checkout.session.completed", obj, secret="whsec_wrong")
    unsigned = client.post(WEBHOOK, json.dumps({"id": "evt"}), content_type="application/json")

    assert (forged.status_code, unsigned.status_code) == (400, 400)
    paying.refresh_from_db()
    assert paying.status == Order.Status.PENDING
    assert not ProcessedWebhookEvent.objects.exists()


def test_other_event_types_are_acknowledged_and_ignored(client):
    assert send_event(client, "customer.updated", {"id": "cus_1"}).status_code == 200
    assert not ProcessedWebhookEvent.objects.exists()


# ---------- Paying ----------


def test_a_paid_checkout_confirms_the_order_and_emails_both(client, paying):
    response = pay_checkout(client, paying.payments.get())

    assert response.status_code == 200
    paying.refresh_from_db()
    assert paying.status == Order.Status.RECEIVED
    assert paying.paid_at is not None
    assert paying.payments.net() == paying.total
    customer, owner = mail.outbox
    assert customer.to == ["pat@example.com"]
    assert paying.get_absolute_url() in customer.body
    assert owner.to == ["owner@example.com"]


def test_the_same_event_delivered_twice_is_applied_once(client, paying):
    payment = paying.payments.get()

    first = pay_checkout(client, payment, event_id="evt_same")
    second = pay_checkout(client, payment, event_id="evt_same")

    assert (first.status_code, second.status_code) == (200, 200)
    assert Payment.objects.count() == 1
    assert len(mail.outbox) == 2
    paying.refresh_from_db()
    assert paying.attention == ""


def test_two_different_events_for_one_payment_are_applied_once(client, paying):
    payment = paying.payments.get()

    pay_checkout(client, payment, event_id="evt_a")
    pay_checkout(client, payment, event_id="evt_b")

    assert len(mail.outbox) == 2


def test_if_applying_an_event_fails_stripe_can_send_it_again(client, paying, monkeypatch):
    payment = paying.payments.get()
    with monkeypatch.context() as patch:

        def broken(*args, **kwargs):
            raise RuntimeError("bug")

        patch.setattr("payments.ledger.payment_received.send", broken)
        with pytest.raises(RuntimeError):
            pay_checkout(client, payment, event_id="evt_same")
    assert not ProcessedWebhookEvent.objects.exists()  # rolled back with everything else

    pay_checkout(client, payment, event_id="evt_same")

    paying.refresh_from_db()
    assert paying.status == Order.Status.RECEIVED


def test_a_failing_email_never_breaks_the_webhook(client, paying, monkeypatch):
    def broken(self, *args, **kwargs):
        raise OSError("quota")

    monkeypatch.setattr("django.core.mail.EmailMultiAlternatives.send", broken)

    assert pay_checkout(client, paying.payments.get()).status_code == 200

    paying.refresh_from_db()
    assert paying.status == Order.Status.RECEIVED
    assert EmailLog.objects.unsent().count() == 2


def test_a_completed_but_unpaid_checkout_changes_nothing(client, paying):
    pay_checkout(client, paying.payments.get(), payment_status="unpaid")

    paying.refresh_from_db()
    assert paying.status == Order.Status.PENDING


def test_checkouts_from_another_site_on_the_same_stripe_account_are_ignored(client, paying):
    obj = {
        "id": "cs_photobooth",
        "payment_status": "paid",
        "payment_intent": "pi_x",
        "amount_total": 15000,
        "metadata": {"order_id": str(paying.pk), "kind": "full"},
    }

    assert send_event(client, "checkout.session.completed", obj).status_code == 200

    paying.refresh_from_db()
    assert paying.status == Order.Status.PENDING


# ---------- Trying again ----------


def test_an_open_checkout_is_reused(paying, fake_stripe):
    again = get_provider().start_checkout(paying, "full")

    assert again == "https://checkout.stripe.com/cs_1"
    assert Payment.objects.count() == 1


def test_a_paid_checkout_whose_webhook_is_late_is_not_charged_again(paying, fake_stripe):
    next(iter(fake_stripe.created.values())).status = "complete"

    url = get_provider().start_checkout(paying, "full")

    assert url == f"https://testserver{paying.get_absolute_url()}?paid=1"
    assert len(fake_stripe.created) == 1


def test_an_expired_checkout_is_replaced(client, paying, fake_stripe):
    next(iter(fake_stripe.created.values())).status = "expired"
    send_event(client, "checkout.session.expired", {"id": "cs_1"})

    response = client.post(reverse("orders:pay", args=[paying.token]))

    assert response.url == "https://checkout.stripe.com/cs_2"
    assert [p.status for p in paying.payments.order_by("pk")] == ["failed", "pending"]


def test_a_paid_order_cannot_be_paid_again(client, paying, fake_stripe):
    pay_checkout(client, paying.payments.get())

    response = client.post(reverse("orders:pay", args=[paying.token]))

    assert response.url == paying.get_absolute_url()
    assert len(fake_stripe.created) == 1


# ---------- Things to check by hand ----------


def test_money_on_a_cancelled_order_is_flagged(client, paying):
    Order.objects.update(status=Order.Status.CANCELLED)

    pay_checkout(client, paying.payments.get())

    paying.refresh_from_db()
    assert paying.status == Order.Status.CANCELLED
    assert "cancelled order" in paying.attention
    assert [message.to for message in mail.outbox] == [["owner@example.com"]]


def test_a_second_payment_is_flagged(client, paying):
    pay_checkout(client, paying.payments.get())
    second = Payment.objects.create(
        order=paying, kind="full", amount=paying.total, checkout_id="cs_late"
    )

    pay_checkout(client, second)

    paying.refresh_from_db()
    assert "wasn't due" in paying.attention
    assert paying.payments.net() == paying.total * 2


def test_a_wrong_amount_is_flagged_and_not_accepted(client, paying):
    pay_checkout(client, paying.payments.get(), amount_total=100)

    paying.refresh_from_db()
    assert paying.status == Order.Status.PENDING
    assert "instead of $45.25" in paying.attention


# ---------- Refunds ----------


def test_refunds_are_cumulative_and_never_counted_twice(client, paying):
    payment = paying.payments.get()
    pay_checkout(client, payment)
    refund = {"payment_intent": f"pi_{payment.pk}", "amount_refunded": 1000}

    send_event(client, "charge.refunded", refund, event_id="evt_r1")
    send_event(client, "charge.refunded", {**refund, "amount_refunded": 4525}, event_id="evt_r2")
    send_event(client, "charge.refunded", refund, event_id="evt_r3")  # the first one again, late

    payment.refresh_from_db()
    assert (payment.refunded, payment.status) == (paying.total, Payment.Status.REFUNDED)
    assert paying.payments.net() == 0
