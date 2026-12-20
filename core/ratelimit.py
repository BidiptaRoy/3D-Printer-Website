"""Per-IP rate limits for public endpoints, counted in the database.

Fixed windows: each (scope, client IP, window) row is incremented with a single atomic UPDATE,
so concurrent requests can't slip past the limit, and every web instance shares the counts
without a Redis/memcached service.
"""

import datetime
import logging
import random
from functools import wraps

from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone

from core.http import client_ip
from core.models import RateLimitWindow

logger = logging.getLogger(__name__)

KEEP_WINDOWS_FOR = datetime.timedelta(days=1)
CLEANUP_CHANCE = 0.01  # forget old windows on about 1 in 100 new windows


def _window_start(now: datetime.datetime, period: int) -> datetime.datetime:
    epoch = int(now.timestamp())
    return datetime.datetime.fromtimestamp(epoch - epoch % period, tz=datetime.UTC)


def hit(key: str, *, limit: int, period: int) -> tuple[bool, int]:
    """Count one request for `key`.

    Returns (allowed, seconds until the window resets). Not allowed once more than `limit`
    requests arrive in one window.
    """
    now = timezone.now()
    start = _window_start(now, period)
    window = RateLimitWindow.objects.filter(key=key[:200], window_start=start)
    created = False
    with transaction.atomic():
        if not window.update(count=F("count") + 1):
            try:
                with transaction.atomic():
                    RateLimitWindow.objects.create(key=key[:200], window_start=start, count=1)
                created = True
            except IntegrityError:  # another request created it first
                window.update(count=F("count") + 1)
        count = 1 if created else window.values_list("count", flat=True).get()
    if created and random.random() < CLEANUP_CHANCE:  # noqa: S311 - not security-sensitive
        RateLimitWindow.objects.filter(window_start__lt=now - KEEP_WINDOWS_FOR).delete()
    retry_after = max(1, int((start + datetime.timedelta(seconds=period) - now).total_seconds()))
    return count <= limit, retry_after


def rate_limit(scope: str, *, limit: int, period: int, methods=("POST",), json=False):
    """Allow `limit` requests per `period` seconds per client IP for `methods` on this view."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.method in methods:
                allowed, retry_after = hit(
                    f"{scope}:{client_ip(request)}", limit=limit, period=period
                )
                if not allowed:
                    logger.warning("Rate limit hit on %s.", scope)  # no IP: keep PII out of logs
                    if json:
                        response = JsonResponse({"error": "Too many requests"}, status=429)
                    else:
                        response = render(request, "429.html", status=429)
                    response["Retry-After"] = str(retry_after)
                    return response
            return view(request, *args, **kwargs)

        return wrapper

    return decorator
