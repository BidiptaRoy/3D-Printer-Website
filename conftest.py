import pytest
from django.core.cache import cache

TURNSTILE_PASS = "test-turnstile-pass"  # noqa: S105 - the only token the fake Turnstile accepts


@pytest.fixture(autouse=True)
def _empty_cache():
    cache.clear()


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
