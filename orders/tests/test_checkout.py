from decimal import Decimal

import pytest
import stripe
from django.urls import reverse

from conftest import CUSTOMER, TURNSTILE_PASS
from core.turnstile import TOKEN_FIELD
from orders.cart import MAX_QUANTITY
from orders.models import Order, StateTaxRate
from payments.models import Payment

pytestmark = pytest.mark.django_db

CART, CHECKOUT = reverse("orders:cart"), reverse("orders:checkout")
FORM = {**CUSTOMER, TOKEN_FIELD: TURNSTILE_PASS}


def add(client, product, **data):
    variant = product.variants.first()
    return client.post(
        reverse("orders:cart_add", args=[product.slug]),
        {"variant": variant.pk, "quantity": 1, **data},
    )


# ---------- Cart ----------


def test_adding_the_same_thing_twice_is_one_line(client, product):
    add(client, product, quantity=2)
    add(client, product, quantity=1)

    content = client.get(CART).content.decode()

    assert "Cart (3)" in content
    assert "$54.00" in content  # 3 × 18


def test_add_ons_make_a_separate_line_and_cost_per_item(client, product):
    gift_box = product.add_ons.create(name="Gift box", price=Decimal("4.00"))
    add(client, product)
    add(client, product, add_ons=[gift_box.pk], quantity=2)

    response = client.get(CART)

    assert [line.total for line in response.context["lines"]] == [18, 44]
    assert response.context["subtotal"] == 62


def test_quantities_can_be_changed_and_lines_removed(client, product):
    add(client, product)
    key = client.get(CART).context["lines"][0].key
    update = reverse("orders:cart_update")

    client.post(update, {"key": key, "quantity": "5"})
    assert client.get(CART).context["lines"][0].quantity == 5
    client.post(update, {"key": key, "quantity": "9999"})
    assert client.get(CART).context["lines"][0].quantity == MAX_QUANTITY
    client.post(update, {"key": key, "quantity": "-1"})  # ignored
    client.post(update, {"key": "1-2-3", "quantity": "1"})  # not in the cart: ignored
    assert len(client.get(CART).context["lines"]) == 1
    client.post(update, {"key": key, "quantity": "0"})
    assert "Your cart is empty" in client.get(CART).content.decode()


def test_another_products_variant_cannot_be_added(client, product):
    other = product.__class__.objects.create(name="Other", slug="other")
    foreign = other.variants.create(price=Decimal("0.01"))

    add(client, product, variant=foreign.pk)

    assert client.get(CART).context["lines"] == []


def test_a_variant_that_is_no_longer_sold_leaves_the_cart(client, product):
    add(client, product)
    product.variants.update(is_active=False)

    assert client.get(CART).context["lines"] == []
    assert client.get(CHECKOUT).url == CART


# ---------- Checkout ----------


def test_checkout_saves_the_order_and_goes_to_stripe(client, product, fake_stripe):
    gift_box = product.add_ons.create(name="Gift box", price=Decimal("4.00"))
    add(client, product, add_ons=[gift_box.pk], quantity=2)

    response = client.post(CHECKOUT, FORM)

    assert response.status_code == 302
    assert response.url == "https://checkout.stripe.com/cs_1"
    order = Order.objects.get()
    assert order.status == Order.Status.PENDING
    assert (order.subtotal, order.shipping, order.tax) == (44, 7, Decimal("2.75"))
    assert order.total == Decimal("53.75")
    item = order.items.get()
    assert item.title == "Tiny cat (Small, Black) + Gift box"
    assert (item.unit_price, item.quantity) == (22, 2)
    payment = Payment.objects.get()
    assert (payment.kind, payment.amount, payment.status) == ("full", order.total, "pending")


def test_what_stripe_shows_adds_up_to_the_total(client, product, fake_stripe):
    StateTaxRate.objects.filter(state="NY").update(is_active=True)
    add(client, product, quantity=3)
    client.post(CHECKOUT, {**FORM, "state": "NY", "zip_code": "10001"})

    params = fake_stripe.v1.checkout.sessions.create.call_args.args[0]
    order = Order.objects.get()
    lines = params["line_items"]
    cents = sum(line["price_data"]["unit_amount"] * line["quantity"] for line in lines)
    assert cents == int(order.total * 100)
    assert [line["price_data"]["product_data"]["name"] for line in lines] == [
        "Tiny cat (Small, Black)",
        "Shipping",
        "NY sales tax (8.875%)",
    ]
    order_url = f"https://testserver/orders/{order.token}/"
    assert params["success_url"] == f"{order_url}?paid=1"
    assert params["cancel_url"] == order_url
    assert params["customer_email"] == "pat@example.com"


def test_the_browser_cannot_set_a_price(client, product, fake_stripe):
    add(client, product, price="0.01", unit_price="0.01")
    client.post(CHECKOUT, {**FORM, "subtotal": "0.01", "total": "0.01", "tax": "0"})

    assert Order.objects.get().total == Decimal("26.13")  # 18.00 + 7.00 + 1.13


def test_a_later_price_change_does_not_touch_the_order(client, product, fake_stripe):
    add(client, product)
    client.post(CHECKOUT, FORM)

    product.variants.update(price=Decimal("99.00"), size="Huge")

    item = Order.objects.get().items.get()
    assert (item.unit_price, item.title) == (18, "Tiny cat (Small, Black)")


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"zip_code": "0221"}, "zip_code"),
        ({"state": "ZZ"}, "state"),
        ({"email": "nope"}, "email"),
        ({"name": ""}, "name"),
        ({TOKEN_FIELD: ""}, "__all__"),
        ({"hp_reference": "x"}, "__all__"),
    ],
)
def test_bad_details_and_bots_do_not_make_an_order(client, product, changes, field):
    add(client, product)

    response = client.post(CHECKOUT, {**FORM, **changes})

    assert response.status_code == 200
    assert field in response.context["form"].errors
    assert not Order.objects.exists()


def test_when_stripe_is_down_the_order_is_kept_and_can_be_paid_later(client, product, fake_stripe):
    sessions = fake_stripe.v1.checkout.sessions
    working = sessions.create.side_effect
    sessions.create.side_effect = stripe.APIConnectionError("down")
    add(client, product)

    response = client.post(CHECKOUT, FORM, follow=True)

    order = Order.objects.get()
    assert response.redirect_chain[-1][0] == order.get_absolute_url()
    assert "Your order is saved" in response.content.decode()
    sessions.create.side_effect = working
    paid = client.post(reverse("orders:pay", args=[order.token]))
    assert paid.url.startswith("https://checkout.stripe.com/")
