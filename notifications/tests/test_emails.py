import datetime
import json
from pathlib import Path
from smtplib import SMTPException

import pytest
import requests
from django.core import mail
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from notifications import emails
from notifications.models import EmailLog

pytestmark = pytest.mark.django_db

CONTEXT = {"reference": "A-1", "name": "Pat"}


@pytest.fixture(autouse=True)
def _sample_template(settings):
    templates = [dict(settings.TEMPLATES[0])]
    templates[0]["DIRS"] = [*templates[0]["DIRS"], Path(__file__).parent / "templates"]
    settings.TEMPLATES = templates


@pytest.fixture
def resend_api(settings, monkeypatch):
    """The real Anymail Resend backend, with Resend's HTTP answers scripted by the test."""
    settings.EMAIL_BACKEND = "anymail.backends.resend.EmailBackend"
    settings.ANYMAIL = {"RESEND_API_KEY": "re_test", "REQUESTS_TIMEOUT": 10}
    answers, calls = [], []

    def request(self, **params):
        calls.append(params)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        status, body = answer
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(body).encode()
        return response

    monkeypatch.setattr(requests.Session, "request", request)
    return answers, calls


def quota_exceeded(name="daily_quota_exceeded"):
    return 429, {"statusCode": 429, "name": name, "message": "You have reached your daily quota."}


def test_a_sent_email_is_logged():
    log = emails.send_email("sample", "pat@example.com", CONTEXT)

    (message,) = mail.outbox
    assert message.subject == "Order A-1 for Pat"
    assert message.to == ["pat@example.com"]
    assert message.cc == message.bcc == []
    assert message.reply_to == ["hello@example.com"]
    assert message.from_email == "Test Brand <orders@mail.example.com>"
    log.refresh_from_db()
    assert (log.status, log.attempts, log.error) == (EmailLog.Status.SENT, 1, "")
    assert log.sent_at


def test_customer_text_cannot_inject_headers_or_html():
    emails.send_email(
        "sample", "pat@example.com", {"reference": "A-1", "name": "<b>Pat</b>\nBcc: x@evil.example"}
    )

    (message,) = mail.outbox
    html = message.alternatives[0][0]
    assert "\n" not in message.subject
    assert message.recipients() == ["pat@example.com"]
    assert "&lt;b&gt;Pat&lt;/b&gt;" in html
    assert '<a href="https://testserver/orders/abc/"' in html


@pytest.mark.parametrize("name", ["daily_quota_exceeded", "monthly_quota_exceeded"])
def test_a_quota_error_is_saved_not_raised(resend_api, name):
    answers, _ = resend_api
    answers.append(quota_exceeded(name))

    log = emails.send_email("sample", "pat@example.com", CONTEXT)

    log.refresh_from_db()
    assert log.status == EmailLog.Status.FAILED
    assert log.error.startswith(f"{name}: ")
    assert log.over_quota
    assert log.attempts == 1


@pytest.mark.parametrize(
    "answer",
    [
        (422, {"statusCode": 422, "name": "validation_error", "message": "Bad `to` field"}),
        (500, {}),
        requests.ConnectionError("Resend is down"),
        requests.Timeout("too slow"),
    ],
)
def test_any_other_provider_failure_is_saved_not_raised(resend_api, answer):
    answers, _ = resend_api
    answers.append(answer)

    log = emails.send_email("sample", "pat@example.com", CONTEXT)

    log.refresh_from_db()
    assert log.status == EmailLog.Status.FAILED
    assert log.error
    assert not log.over_quota


def test_a_broken_template_is_saved_not_raised():
    log = emails.send_email("no-such-template", "pat@example.com")

    log.refresh_from_db()
    assert log.status == EmailLog.Status.FAILED
    assert not log.can_resend  # there's nothing to send


def test_it_survives_not_being_able_to_write_the_log(monkeypatch):
    def broken(self, *args, **kwargs):
        raise RuntimeError("database trouble")

    monkeypatch.setattr(EmailLog, "save", broken)

    assert emails.send_email("sample", "pat@example.com", CONTEXT) is None


def test_the_recipient_is_not_written_to_the_server_log(resend_api, caplog):
    answers, _ = resend_api
    answers.append(quota_exceeded())

    emails.send_email("sample", "pat@example.com", CONTEXT)

    assert "daily_quota_exceeded" in caplog.text
    assert "pat@example.com" not in caplog.text


# ---------- Transactions ----------


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_on_commit_sends_after_the_commit_and_not_after_a_rollback():
    with transaction.atomic():
        emails.send_email_on_commit("sample", "pat@example.com", CONTEXT)
        assert mail.outbox == []
    assert len(mail.outbox) == 1

    with pytest.raises(ValueError), transaction.atomic():  # noqa: PT012
        emails.send_email_on_commit("sample", "pat@example.com", CONTEXT)
        raise ValueError("rolled back")
    assert len(mail.outbox) == 1


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_the_owner_gets_a_separate_email():
    emails.send_email_on_commit("sample", "pat@example.com", CONTEXT)
    emails.notify_owner("sample", CONTEXT)

    assert [message.to for message in mail.outbox] == [["pat@example.com"], ["owner@example.com"]]


def test_no_owner_address_is_not_an_error(settings):
    settings.OWNER_EMAIL = ""

    emails.notify_owner("sample", CONTEXT)

    assert not EmailLog.objects.exists()


# ---------- Resend ----------


def test_resend_sends_the_same_email_and_counts_the_attempt(resend_api):
    answers, calls = resend_api
    answers += [quota_exceeded(), (200, {"id": "email-1"})]
    log = emails.send_email("sample", "pat@example.com", CONTEXT)

    assert emails.resend(log) is True

    log.refresh_from_db()
    assert (log.status, log.attempts, log.error) == (EmailLog.Status.SENT, 2, "")
    assert calls[0]["data"] == calls[1]["data"]


def test_a_failed_resend_can_be_tried_again(resend_api):
    answers, _ = resend_api
    answers += [quota_exceeded(), quota_exceeded()]
    log = emails.send_email("sample", "pat@example.com", CONTEXT)

    assert emails.resend(log) is False

    log.refresh_from_db()
    assert (log.status, log.attempts) == (EmailLog.Status.FAILED, 2)


def test_resend_never_sends_a_second_copy():
    log = emails.send_email("sample", "pat@example.com", CONTEXT)

    assert emails.resend(log) is False
    assert len(mail.outbox) == 1


def test_an_email_cut_off_while_sending_becomes_resendable():
    log = EmailLog.objects.create(to="pat@example.com", template="sample", subject="s", body="b")
    assert not EmailLog.objects.unsent().exists()  # it may still be on its way

    EmailLog.objects.update(updated_at=timezone.now() - datetime.timedelta(minutes=11))

    assert EmailLog.objects.unsent().get() == log
    assert emails.resend(log) is True


def test_staff_can_resend_from_the_admin(admin_client, monkeypatch):
    def broken(self, *args, **kwargs):
        raise SMTPException("nope")

    with monkeypatch.context() as patch:
        patch.setattr("django.core.mail.EmailMultiAlternatives.send", broken)
        log = emails.send_email("sample", "pat@example.com", CONTEXT)
    assert log.status == EmailLog.Status.FAILED

    admin_client.post(
        reverse("admin:notifications_emaillog_changelist"),
        {"action": "resend_selected", "_selected_action": [log.pk]},
    )

    log.refresh_from_db()
    assert log.status == EmailLog.Status.SENT
