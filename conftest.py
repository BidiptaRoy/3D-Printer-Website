from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import stripe
from django.core.cache import cache
from django.core.signals import setting_changed
from django.dispatch import receiver
from django.utils.functional import empty
from django_otp import DEVICE_ID_SESSION_KEY
from django_otp.plugins.otp_totp.models import TOTPDevice

from catalog.models import Product, ShippingClass
from figurines.models import CustomRequest, FigurineSize
from figurines.services import FigurineDetails, create_custom_request
from orders.models import Order
from orders.services import NewItem, create_order
from uploads.storage import R2Storage, private_files
from uploads.tests.helpers import FakeR2

TURNSTILE_PASS = "test-turnstile-pass"  # noqa: S105 - the only token the fake Turnstile accepts


@pytest.fixture(autouse=True)
def _empty_cache():
    cache.clear()


@receiver(setting_changed)
def _forget_private_files(*, setting, **kwargs):
    """Django does the same for `default_storage`."""
    if setting == "STORAGES":
        private_files._wrapped = empty


@pytest.fixture(autouse=True)
def _files_in_tmp(settings, tmp_path):
    """Each test has its own empty public and private file stores."""
    stores = {alias: dict(store) for alias, store in settings.STORAGES.items()}
    for alias in ("default", "private"):
        stores[alias]["OPTIONS"] = {"alias": alias, "location": tmp_path / alias}
    settings.STORAGES = stores


@pytest.fixture
def r2(settings, monkeypatch):
    """Both buckets on a fake R2, behind the real R2Storage."""
    fake = FakeR2()
    monkeypatch.setattr(R2Storage, "client", fake)
    common = {
        "endpoint_url": "https://accountid.r2.cloudflarestorage.com",
        "access_key": "key",
        "secret_key": "secret",
        "region_name": "auto",
        "signature_version": "s3v4",
        "addressing_style": "path",
    }
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {
            "BACKEND": "uploads.storage.R2Storage",
            "OPTIONS": {
                **common,
                "bucket_name": "pub",
                "object_parameters": {"CacheControl": "public, max-age=31536000, immutable"},
            },
        },
        "private": {
            "BACKEND": "uploads.storage.R2Storage",
            "OPTIONS": {**common, "bucket_name": "priv"},
        },
    }
    return fake


@pytest.fixture(autouse=True)
def _fake_turnstile(monkeypatch):
    """Tests never call Cloudflare. A form passes the spam check with TURNSTILE_PASS as its
    `cf-turnstile-response`; core/tests/test_spam.py tests the real verifier with a fake HTTP."""

    def refuse(*args, **kwargs):
        raise RuntimeError("A test tried to call Cloudflare.")

    monkeypatch.setattr("core.turnstile.requests.post", refuse)
    monkeypatch.setattr("core.turnstile.verify", lambda token, ip: token == TURNSTILE_PASS)


@pytest.fixture(autouse=True)
def _no_real_stripe(monkeypatch):
    """Tests must never reach Stripe; use the `fake_stripe` fixture."""

    def refuse(*args, **kwargs):
        raise RuntimeError("Stripe was called in a test without the fake_stripe fixture.")

    monkeypatch.setattr(stripe, "StripeClient", refuse)


@pytest.fixture
def fake_stripe(monkeypatch):
    """A mock StripeClient. Each checkout it creates gets its own ID: cs_1, cs_2, …"""
    client = MagicMock(name="StripeClient")
    sessions = client.v1.checkout.sessions
    by_key = {}

    def create(params, options):
        key = options["idempotency_key"]
        if key not in by_key:
            number = len(by_key) + 1
            by_key[key] = SimpleNamespace(
                id=f"cs_{number}", url=f"https://checkout.stripe.com/cs_{number}", status="open"
            )
        return by_key[key]

    sessions.create.side_effect = create
    sessions.retrieve.side_effect = lambda id: next(s for s in by_key.values() if s.id == id)
    client.created = by_key
    monkeypatch.setattr(stripe, "StripeClient", lambda *args, **kwargs: client)
    return client


CUSTOMER = {
    "name": "Pat Quinn",
    "email": "pat@example.com",
    "phone": "",
    "address1": "1 Test St",
    "address2": "",
    "city": "Boston",
    "state": "MA",
    "zip_code": "02215",
}


@pytest.fixture
def make_order(product):
    """An unpaid catalog order for two tiny cats: 36.00 + 7.00 shipping + 2.25 MA tax."""

    def _make(quantity=2, **customer) -> Order:
        variant = product.variants.get()
        item = NewItem(
            name=product.name,
            unit_price=variant.price,
            shipping_class=product.shipping_class,
            quantity=quantity,
            options=variant.options,
            variant=variant,
        )
        return create_order(
            kind=Order.Kind.CATALOG, customer={**CUSTOMER, **customer}, items=[item]
        )

    return _make


@pytest.fixture
def make_custom(db):
    """An 8 cm figurine with a base: 74.00 + 7.00 shipping + 4.63 MA tax = 85.63, of which 42.82
    is the deposit. Unpaid, unless it's given a later `status`: then it has what that step needs."""

    def _make(status=CustomRequest.Status.AWAITING_DEPOSIT, **customer) -> CustomRequest:
        steps = list(CustomRequest.Status)
        details = FigurineDetails(
            size=FigurineSize.objects.get(height_cm=8),
            photo_keys=["photos/front.jpg", "photos/side.jpg"],
            with_base=True,
            engraving_text="Biscuit, 2026",
            notes="He has one white paw.",
        )
        custom_request = create_custom_request({**CUSTOMER, **customer}, details)
        order, reached = custom_request.order, steps.index(status)
        if reached >= steps.index(CustomRequest.Status.RECEIVED):
            custom_request.deposit_paid = True
            order.status = Order.Status.RECEIVED
        if reached >= steps.index(CustomRequest.Status.PREVIEW_READY):
            custom_request.preview_glb = "previews/biscuit.glb"
        if reached >= steps.index(CustomRequest.Status.PRINTING):
            custom_request.balance_paid = True
            order.status = Order.Status.PRINTING
        custom_request.status = status
        order.save()
        custom_request.save()
        return custom_request

    return _make


def verify_otp(client, user) -> TOTPDevice:
    """Mark the client's logged-in session as past the second step of the staff login."""
    device = TOTPDevice.objects.create(user=user, name="Test app", confirmed=True)
    session = client.session
    session[DEVICE_ID_SESSION_KEY] = device.persistent_id
    session.save()
    return device


@pytest.fixture
def admin_client(client, admin_user):
    """Staff signed in with both steps. (pytest-django's own version calls login() without a
    request, which django-axes refuses.)"""
    client.force_login(admin_user)
    verify_otp(client, admin_user)
    return client


@pytest.fixture
def product(db):
    """A figurine-class product with one variant at $18."""
    product = Product.objects.create(
        name="Tiny cat", slug="tiny-cat", shipping_class=ShippingClass.FIGURINE
    )
    product.variants.create(size="Small", color="Black", price=Decimal("18.00"))
    return product
