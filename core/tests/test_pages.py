import pytest
from django.urls import reverse

from core.markdown import render_markdown
from core.models import Page, StoreSettings

pytestmark = pytest.mark.django_db


def test_home_shows_the_brand_and_the_editable_hero(client):
    store = StoreSettings.load()
    store.hero_title = "Tiny you"
    store.save()

    content = client.get("/").content.decode()

    assert "Test Brand" in content
    assert "Tiny you" in content


@pytest.mark.parametrize("slug", ["faq", "shipping", "returns", "privacy", "terms"])
def test_policy_pages_come_with_placeholder_text(client, slug):
    response = client.get(f"/{slug}/")

    assert response.status_code == 200
    assert "Placeholder text" in response.content.decode()


def test_editing_a_page_changes_the_site(client):
    Page.objects.filter(slug="faq").update(body="## New question\n\nNew *answer*")

    content = client.get("/faq/").content.decode()

    assert "<h2>New question</h2>" in content
    assert "<em>answer</em>" in content


def test_unknown_page_is_a_404_with_the_site_around_it(client):
    response = client.get("/nope/")

    assert response.status_code == 404
    assert "Page not found" in response.content.decode()


@pytest.mark.parametrize(
    "payload",
    [
        "<script>alert(1)</script>",
        '<img src=x onerror="alert(1)">',
        "[click](javascript:alert(1))",
        '<a href="https://example.com" onclick="alert(1)">x</a>',
        '<iframe src="https://evil.example"></iframe>',
        '<p style="position:fixed">overlay</p>',
    ],
)
def test_markdown_strips_dangerous_html(payload):
    html = render_markdown(payload)

    for bad in ("<script", "onerror", "javascript:", "onclick", "<iframe", "style="):
        assert bad not in html


def test_analytics_script_only_with_a_token(client, settings):
    assert "cloudflareinsights" not in client.get("/").content.decode()

    settings.CLOUDFLARE_ANALYTICS_TOKEN = "abc123"

    content = client.get("/").content.decode()
    assert """data-cf-beacon='{"token": "abc123"}'""" in content


def test_pages_send_a_strict_content_security_policy(client):
    policy = client.get(reverse("core:home"))["Content-Security-Policy"]

    assert "default-src 'self'" in policy
    assert "script-src 'self' https://challenges.cloudflare.com" in policy
    assert "unsafe" not in policy
