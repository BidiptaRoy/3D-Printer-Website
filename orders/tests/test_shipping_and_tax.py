from decimal import Decimal

import pytest
from django.urls import reverse

from catalog.models import ShippingClass
from core.models import StoreSettings
from orders.models import StateTaxRate
from orders.shipping import get_shipping_provider
from orders.shipping.base import Destination, Parcel
from orders.shipping.carriers import tracking_url
from orders.tax import StripeTax, get_tax_calculator

pytestmark = pytest.mark.django_db

BOSTON = Destination("MA", "02215")
SMALL, FIGURINE = ShippingClass.SMALL, ShippingClass.FIGURINE


def shipping(subtotal, *classes) -> Decimal:
    parcel = Parcel(Decimal(subtotal), frozenset(classes))
    return get_shipping_provider().quote(parcel, BOSTON)


def tax(subtotal, ship, state) -> tuple[Decimal, str]:
    result = get_tax_calculator().calculate(
        subtotal=Decimal(subtotal), shipping=Decimal(ship), to=Destination(state, "00000")
    )
    return result.amount, result.label


# ---------- Shipping ----------


@pytest.mark.parametrize(
    ("subtotal", "classes", "expected"),
    [
        ("10.00", [SMALL], "5.00"),
        ("10.00", [FIGURINE], "7.00"),
        ("10.00", [SMALL, FIGURINE], "7.00"),  # one charge per order, the higher one
        ("74.99", [FIGURINE], "7.00"),
        ("75.00", [FIGURINE], "0.00"),
        ("200.00", [SMALL], "0.00"),
    ],
)
def test_flat_rates(subtotal, classes, expected):
    assert shipping(subtotal, *classes) == Decimal(expected)


def test_rates_come_from_store_settings():
    store = StoreSettings.load()
    store.shipping_small = Decimal("6.50")
    store.free_shipping_from = None  # never free
    store.save()

    assert shipping("500.00", SMALL) == Decimal("6.50")


def test_labels_are_bought_by_hand_for_now(make_order):
    with pytest.raises(NotImplementedError):
        get_shipping_provider().buy_label(make_order())


@pytest.mark.parametrize(
    ("carrier", "number", "expected"),
    [
        ("usps", "9400 1", "https://tools.usps.com/go/TrackConfirmAction?tLabels=9400%201"),
        ("ups", "1Z999", "https://www.ups.com/track?tracknum=1Z999"),
        ("fedex", "7777", "https://www.fedex.com/fedextrack/?trknbr=7777"),
        ("usps", "", ""),
        ("", "123", ""),
    ],
)
def test_tracking_links(carrier, number, expected):
    assert tracking_url(carrier, number) == expected


# ---------- Tax ----------


def test_massachusetts_taxes_the_goods_but_not_shipping():
    assert tax("36.00", "7.00", "MA") == (Decimal("2.25"), "MA sales tax (6.25%)")


def test_only_massachusetts_is_collected_at_first():
    assert list(StateTaxRate.objects.filter(is_active=True).values_list("state", flat=True)) == [
        "MA"
    ]
    assert tax("36.00", "7.00", "NY") == (Decimal("0.00"), "")


def test_new_york_taxes_shipping_too_once_its_turned_on():
    StateTaxRate.objects.filter(state="NY").update(is_active=True)

    # 8.875% of 43.00 is 3.81625
    assert tax("36.00", "7.00", "NY") == (Decimal("3.82"), "NY sales tax (8.875%)")


def test_half_cents_round_up():
    assert tax("0.40", "0", "MA")[0] == Decimal("0.03")  # 0.025


def test_states_without_a_rate_are_not_taxed():
    assert tax("36.00", "7.00", "CA") == (Decimal("0.00"), "")


def test_a_state_can_be_switched_off():
    StateTaxRate.objects.filter(state="MA").update(is_active=False)

    assert tax("36.00", "7.00", "MA")[0] == 0


def test_tax_can_be_switched_off_altogether():
    store = StoreSettings.load()
    store.tax_enabled = False
    store.save()

    assert tax("36.00", "7.00", "MA") == (Decimal("0.00"), "")


def test_stripe_tax_is_only_a_stub(settings):
    settings.TAX_CALCULATOR = "stripe"

    assert isinstance(get_tax_calculator(), StripeTax)
    with pytest.raises(NotImplementedError):
        tax("1", "1", "MA")


def test_staff_can_turn_new_york_on_and_change_its_rate(admin_client):
    new_york = StateTaxRate.objects.get(state="NY")
    page = reverse("admin:orders_statetaxrate_change", args=[new_york.pk])
    data = {"state": "NY", "percent": "8.625", "taxes_shipping": "on", "is_active": "on"}

    assert admin_client.post(page, data).status_code == 302

    assert tax("100.00", "0", "NY") == (Decimal("8.63"), "NY sales tax (8.625%)")
