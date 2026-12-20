import datetime

from django.db import models
from django.db.models import Q
from django.utils import timezone

# What Resend calls its sending limits (HTTP 429). The daily one resets at midnight UTC.
QUOTA_ERRORS = ("daily_quota_exceeded", "monthly_quota_exceeded")
# An email still "sending" after this long was cut off (the server restarted mid-send).
STUCK_AFTER = datetime.timedelta(minutes=10)


class EmailLogQuerySet(models.QuerySet):
    def unsent(self):
        """Emails that need a person: failed, or cut off while sending."""
        return self.filter(
            Q(status=EmailLog.Status.FAILED)
            | Q(status=EmailLog.Status.SENDING, updated_at__lt=timezone.now() - STUCK_AFTER)
        )


class EmailLog(models.Model):
    """One email the site sent or tried to send (notifications/emails.py).

    The finished subject and text are kept, so a resend is exactly the email that failed, even
    if the order has moved on since.
    """

    class Status(models.TextChoices):
        SENDING = "sending", "Sending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    to = models.EmailField()
    template = models.CharField(max_length=80)
    subject = models.CharField(max_length=255, blank=True)
    body = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SENDING)
    error = models.TextField(blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    objects = EmailLogQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.template} ({self.get_status_display()})"

    @property
    def over_quota(self) -> bool:
        return self.status == self.Status.FAILED and self.error.startswith(QUOTA_ERRORS)

    @property
    def can_resend(self) -> bool:
        return bool(self.body) and self.status != self.Status.SENT
