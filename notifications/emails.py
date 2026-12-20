"""The only way this site sends email.

`send_email()` never raises: whatever goes wrong (a template error, the provider being down, the
daily quota) is saved on an EmailLog row, which staff can resend from the dashboard. Callers
inside a transaction use `send_email_on_commit()`, so an email never goes out for a change that
was rolled back, and a slow provider never holds a database lock.

An email is one text template, `templates/emails/<name>.txt`: "Subject: …" on the first line,
a blank line, then the text. The HTML version is made from that text.

Every email has exactly one recipient and no CC or BCC: each recipient counts against the
provider's quota, and a customer should never see another address. The owner's notifications are
separate emails (`notify_owner`).
"""

import logging
from email.utils import formataddr

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.db.models import F
from django.template.loader import render_to_string
from django.utils import timezone

from .models import EmailLog

logger = logging.getLogger(__name__)


def send_email(template: str, to: str, context: dict | None = None) -> EmailLog | None:
    """Render and send one email. Returns its log row (check `.status`), or None if not even
    that could be saved. Never raises."""
    try:
        log = EmailLog(to=to, template=template)
        try:
            log.subject, log.body = render_email(template, context or {})
        except Exception as error:
            logger.exception("Email %s couldn't be rendered.", template)
            log.status = EmailLog.Status.FAILED
            log.error = describe_error(error)
        with transaction.atomic():  # a savepoint, so a failure here can't poison the caller's
            log.save()
        if log.status != EmailLog.Status.FAILED:
            _deliver(log)
        return log
    except Exception:
        logger.exception("Email %s failed and couldn't be logged.", template)
        return None


def send_email_on_commit(template: str, to: str, context: dict | None = None) -> None:
    """`send_email()` once the current transaction commits (right away if there is none)."""
    transaction.on_commit(lambda: send_email(template, to, context), robust=True)


def notify_owner(template: str, context: dict | None = None) -> None:
    """A separate email to the store's owner, once the current transaction commits."""
    if not settings.OWNER_EMAIL:
        logger.warning("OWNER_EMAIL isn't set; %s wasn't sent.", template)
        return
    send_email_on_commit(template, settings.OWNER_EMAIL, context)


def resend(log: EmailLog) -> bool:
    """Try an unsent email again. Returns whether it went out. False too if it already had, or
    if another click is sending it right now."""
    claimed = (
        EmailLog.objects.unsent()
        .filter(pk=log.pk)
        .exclude(body="")
        .update(status=EmailLog.Status.SENDING, updated_at=timezone.now())
    )
    if not claimed:
        return False
    log.refresh_from_db()
    _deliver(log)
    return log.status == EmailLog.Status.SENT


def render_email(template: str, context: dict) -> tuple[str, str]:
    """(subject, text) of `templates/emails/<template>.txt`."""
    context = {
        "brand_name": settings.BRAND_NAME,
        "site_url": settings.SITE_URL,
        "support_email": settings.SUPPORT_EMAIL,
        **context,
    }
    first_line, _, body = render_to_string(f"emails/{template}.txt", context).partition("\n")
    if not first_line.startswith("Subject:"):
        raise ValueError(f"emails/{template}.txt must start with 'Subject:'.")
    subject = " ".join(first_line.removeprefix("Subject:").split())
    return subject[:255], body.strip() + "\n"


def _deliver(log: EmailLog) -> None:
    """Hand `log` to the email provider and record what happened."""
    try:
        message = EmailMultiAlternatives(
            subject=log.subject,
            body=log.body,
            from_email=_from_address(),
            to=[log.to],
            reply_to=[settings.SUPPORT_EMAIL] if settings.SUPPORT_EMAIL else None,
        )
        html = render_to_string("emails/base.html", {"subject": log.subject, "body": log.body})
        message.attach_alternative(html, "text/html")
        message.send()
    except Exception as error:
        log.status = EmailLog.Status.FAILED
        log.error = describe_error(error)
        # No traceback: Anymail's has the recipient in it. `logger.error` reaches Sentry.
        logger.error("Email %s (log %s) failed: %s", log.template, log.pk, _error_name(error))
    else:
        log.status = EmailLog.Status.SENT
        log.error = ""
        log.sent_at = timezone.now()
    EmailLog.objects.filter(pk=log.pk).update(
        status=log.status,
        error=log.error,
        sent_at=log.sent_at,
        attempts=F("attempts") + 1,
        updated_at=timezone.now(),
    )
    log.attempts += 1


def _from_address() -> str:
    address = settings.DEFAULT_FROM_EMAIL
    return address if "<" in address else formataddr((settings.BRAND_NAME, address))


def _provider_error(error: Exception) -> dict:
    """The provider's JSON error, such as {"name": "daily_quota_exceeded", "message": …}."""
    try:
        details = error.response.json()
    except Exception:
        return {}
    return details if isinstance(details, dict) else {}


def _error_name(error: Exception) -> str:
    status = getattr(getattr(error, "response", None), "status_code", None)
    name = _provider_error(error).get("name") or (f"HTTP {status}" if status else "")
    return name or type(error).__name__


def describe_error(error: Exception) -> str:
    """What staff see. Starts with the provider's own error name when there is one, which is how
    EmailLog.over_quota recognizes a quota error."""
    message = _provider_error(error).get("message") or str(error)
    return f"{_error_name(error)}: {message}"[:1000]
