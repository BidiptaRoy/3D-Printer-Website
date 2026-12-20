from decimal import Decimal

import pytest
from django.core.cache import cache
from django.core.signals import setting_changed
from django.dispatch import receiver
from django.utils.functional import empty

from catalog.models import Product, ShippingClass
from uploads.storage import private_files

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


@pytest.fixture(autouse=True)
def _fake_turnstile(monkeypatch):
    """Tests never call Cloudflare. A form passes the spam check with TURNSTILE_PASS as its
    `cf-turnstile-response`; core/tests/test_spam.py tests the real verifier with a fake HTTP."""

    def refuse(*args, **kwargs):
        raise RuntimeError("A test tried to call Cloudflare.")

    monkeypatch.setattr("core.turnstile.requests.post", refuse)
    monkeypatch.setattr("core.turnstile.verify", lambda token, ip: token == TURNSTILE_PASS)


@pytest.fixture
def admin_client(client, admin_user):
    """pytest-django's version calls login() without a request, which django-axes refuses."""
    client.force_login(admin_user)
    return client


@pytest.fixture
def product(db):
    """A figurine-class product with one variant at $18."""
    product = Product.objects.create(
        name="Tiny cat", slug="tiny-cat", shipping_class=ShippingClass.FIGURINE
    )
    product.variants.create(size="Small", color="Black", price=Decimal("18.00"))
    return product
