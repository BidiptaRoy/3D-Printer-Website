from types import SimpleNamespace

import pytest
import requests
from django import forms

import core.turnstile
from conftest import TURNSTILE_PASS
from core.spam import HoneypotMixin, TurnstileMixin

REAL_VERIFY = core.turnstile.verify  # captured before the autouse fake replaces it


class ExampleForm(TurnstileMixin, HoneypotMixin, forms.Form):
    email = forms.EmailField()


def example(rf, **data):
    data = {"email": "pat@example.com", core.turnstile.TOKEN_FIELD: TURNSTILE_PASS, **data}
    return ExampleForm(data, request=rf.post("/"))


def test_a_real_submission_passes(rf):
    assert example(rf).is_valid()


def test_a_filled_honeypot_is_rejected(rf):
    assert example(rf, hp_reference="http://spam.example").has_error("__all__", "spam")


@pytest.mark.parametrize("token", ["", "forged"])
def test_turnstile_needs_a_valid_token(rf, token):
    form = example(rf, **{core.turnstile.TOKEN_FIELD: token})

    assert form.has_error("__all__", "turnstile")


def test_turnstile_is_checked_only_after_the_rest_is_valid(rf, monkeypatch):
    calls = []
    monkeypatch.setattr("core.turnstile.verify", lambda token, ip: calls.append(token) or True)

    assert not example(rf, email="not-an-email").is_valid()
    assert calls == []  # a token can only be used once; don't spend it on a form that fails


def fake_post(result=None, error=None):
    sent = {}

    def post(url, data, timeout):
        sent.update(url=url, data=data, timeout=timeout)
        if error:
            raise error
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: result)

    return post, sent


def test_verify_sends_token_and_ip_and_accepts_success(monkeypatch, settings):
    settings.TURNSTILE_SECRET_KEY = "secret-key"
    post, sent = fake_post({"success": True})
    monkeypatch.setattr("core.turnstile.requests.post", post)

    assert REAL_VERIFY("token-123", "203.0.113.9") is True
    assert sent["data"] == {
        "secret": "secret-key",
        "response": "token-123",
        "remoteip": "203.0.113.9",
    }


@pytest.mark.parametrize(
    ("result", "error"),
    [
        ({"success": False, "error-codes": ["invalid-input-response"]}, None),
        (None, requests.ConnectionError("down")),
        (None, requests.Timeout("slow")),
    ],
)
def test_verify_fails_closed(monkeypatch, result, error):
    post, _ = fake_post(result, error)
    monkeypatch.setattr("core.turnstile.requests.post", post)

    assert REAL_VERIFY("token", "203.0.113.9") is False


def test_verify_rejects_without_token_or_secret(settings):
    assert REAL_VERIFY("", "1.2.3.4") is False
    settings.TURNSTILE_SECRET_KEY = ""
    assert REAL_VERIFY("token", "1.2.3.4") is False
