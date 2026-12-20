import datetime

import pytest
from django.http import HttpResponse
from django.utils import timezone

from core.models import RateLimitWindow
from core.ratelimit import hit, rate_limit

pytestmark = pytest.mark.django_db


def test_hit_allows_up_to_the_limit_per_key():
    allowed = [hit("t:1.1.1.1", limit=3, period=60)[0] for _ in range(4)]

    assert allowed == [True, True, True, False]
    assert hit("t:2.2.2.2", limit=3, period=60)[0] is True  # other IPs are counted separately


def test_old_windows_are_cleaned_up(monkeypatch):
    monkeypatch.setattr("core.ratelimit.CLEANUP_CHANCE", 1.0)
    old = RateLimitWindow.objects.create(
        key="t:old", window_start=timezone.now() - datetime.timedelta(days=2), count=5
    )

    hit("t:new", limit=1, period=60)

    assert not RateLimitWindow.objects.filter(pk=old.pk).exists()


def test_a_limited_view_answers_429_with_retry_after(rf):
    @rate_limit("demo", limit=2, period=3600)
    def view(request):
        return HttpResponse("ok")

    assert [view(rf.post("/")).status_code for _ in range(3)] == [200, 200, 429]
    blocked = view(rf.post("/"))
    assert 1 <= int(blocked["Retry-After"]) <= 3600
    assert "Please slow down" in blocked.content.decode()
    assert view(rf.get("/")).status_code == 200  # reading isn't limited


def test_json_views_get_a_json_429(rf):
    @rate_limit("demo-json", limit=0, period=60, json=True)
    def view(request):
        return HttpResponse("ok")

    assert view(rf.post("/"))["Content-Type"] == "application/json"
