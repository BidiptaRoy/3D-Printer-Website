"""Deployment: health check, one domain, noindex, production settings, render.yaml, Sentry."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from config.settings.sentry import before_send

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
RENDER_HOST = "figurine-store.onrender.com"


# ---------- Health check ----------


def test_health_check_answers_on_any_host_without_the_database(client):
    # No django_db mark: a query here would fail the test. Render calls this every few seconds,
    # and a query each time would keep Neon awake around the clock.
    response = client.get("/healthz/", HTTP_HOST="10.0.0.5:10000")

    assert response.status_code == 200
    assert response.content == b"ok"


# ---------- One domain ----------


@pytest.fixture
def custom_domain(settings):
    settings.SITE_URL = "https://example.com"
    settings.ALLOWED_HOSTS = ["example.com", "www.example.com", RENDER_HOST]


@pytest.mark.parametrize("host", [RENDER_HOST, "www.example.com"])
def test_other_hosts_redirect_to_the_same_path_on_the_domain(client, custom_domain, host):
    response = client.get("/shop/?a=1", HTTP_HOST=host)

    assert response.status_code == 301
    assert response["Location"] == "https://example.com/shop/?a=1"


@pytest.mark.django_db
def test_posts_are_never_redirected(client, custom_domain):
    assert client.post("/faq/", HTTP_HOST=RENDER_HOST).status_code != 301


def test_an_unknown_host_is_refused(client, custom_domain):
    assert client.get("/", HTTP_HOST="evil.example").status_code == 400


@pytest.mark.django_db
def test_no_redirect_before_the_domain_is_connected(client, settings):
    settings.SITE_URL = "https://example.com"
    settings.ALLOWED_HOSTS = [RENDER_HOST]

    assert client.get("/", HTTP_HOST=RENDER_HOST).status_code == 200


# ---------- Search engines ----------


@pytest.mark.django_db
def test_search_engines_are_kept_out_until_launch(client, settings):
    assert client.get("/")["X-Robots-Tag"] == "noindex, nofollow"
    assert b"Disallow: /\n" in client.get("/robots.txt").content

    settings.SITE_INDEXABLE = True

    assert "X-Robots-Tag" not in client.get("/")
    robots = client.get("/robots.txt").content.decode()
    assert "Disallow: /\n" not in robots
    assert settings.ADMIN_URL not in robots  # never advertise the staff path


# ---------- Production settings ----------

PRODUCTION_ENV = {
    "DJANGO_SETTINGS_MODULE": "config.settings.production",
    "DJANGO_SECRET_KEY": "test-only-not-a-real-secret-0123456789abcdefghijklmnopqrstuvwxyz",
    "DJANGO_ADMIN_URL": "studio/",
    "DATABASE_URL": "postgres://u:p@ep-x-pooler.us-east-1.aws.neon.tech/db?sslmode=require",
    "RENDER_EXTERNAL_HOSTNAME": RENDER_HOST,
    "RENDER_EXTERNAL_URL": f"https://{RENDER_HOST}",
}

PRINT_SETTINGS = """
import json, django
django.setup()
from django.conf import settings
print(json.dumps({
    "site_url": settings.SITE_URL,
    "hosts": settings.ALLOWED_HOSTS,
    "origins": settings.CSRF_TRUSTED_ORIGINS,
    "database": settings.DATABASES["default"],
}))
"""


def run_production_settings(tmp_path, **overrides):
    """Load the production settings in a fresh process, from a copy of config/ so no real .env
    is read; the apps import from the repo."""
    shutil.copytree(REPO_ROOT / "config", tmp_path / "config")
    ours = re.findall(r"^(\w+)=", (REPO_ROOT / ".env.example").read_text(), re.M)
    env = {k: v for k, v in os.environ.items() if k not in ours}
    env.update(PRODUCTION_ENV, **overrides)
    env["PYTHONPATH"] = str(REPO_ROOT)  # after the cwd, so the copied config/ wins
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", PRINT_SETTINGS],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_production_works_on_renders_own_address_and_is_ready_for_neon(tmp_path):
    result = run_production_settings(tmp_path)

    assert result.returncode == 0, result.stderr
    values = json.loads(result.stdout)
    assert values["site_url"] == f"https://{RENDER_HOST}"  # until SITE_URL is set
    assert values["hosts"] == [RENDER_HOST]
    assert values["origins"] == [f"https://{RENDER_HOST}"]
    database = values["database"]
    assert database["CONN_MAX_AGE"] > 0
    assert database["CONN_HEALTH_CHECKS"] is True
    assert database["DISABLE_SERVER_SIDE_CURSORS"] is True  # for Neon's pooler
    assert database["OPTIONS"]["sslmode"] == "require"


def test_production_refuses_to_start_with_a_blank_secret_key(tmp_path):
    result = run_production_settings(tmp_path, DJANGO_SECRET_KEY="")

    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr


# ---------- render.yaml ----------


@pytest.fixture(scope="module")
def web():
    blueprint = yaml.safe_load((REPO_ROOT / "render.yaml").read_text())
    assert "databases" not in blueprint  # the database is on Neon
    (service,) = blueprint["services"]  # and there's no worker or cron job
    return service


def test_blueprint_is_one_free_web_service_that_migrates_in_its_build(web):
    assert web["type"] == "web"
    assert web["plan"] == "free"
    assert "manage.py migrate" in web["buildCommand"]
    assert "preDeployCommand" not in web  # not available on the free plan


def test_blueprint_never_contains_a_secret_and_every_variable_is_documented(web):
    variables = {var["key"]: var for var in web["envVars"]}
    asked_for = {key for key, var in variables.items() if var.get("sync") is False}
    documented = set(re.findall(r"^(\w+)=", (REPO_ROOT / ".env.example").read_text(), re.M))
    guide = (REPO_ROOT / "docs" / "LAUNCH_GUIDE.md").read_text(encoding="utf-8")

    assert asked_for <= documented
    assert all("value" not in variables[key] for key in asked_for)
    for key, variable in variables.items():
        if re.search(r"SECRET|_KEY$|TOKEN|DATABASE_URL|ADMIN_URL", key):
            assert "value" not in variable, f"{key} looks like a secret"
        assert key in guide or key in ("UV_PROJECT_ENVIRONMENT", "WEB_CONCURRENCY")


# ---------- Sentry ----------


def test_order_links_are_removed_from_error_reports():
    event = {
        "request": {"url": "https://example.com/orders/AbC-123_456789012345678901234567/pay/"},
        "breadcrumbs": {"values": [{"message": "GET /orders/AbC-123_456789012345678901234567/"}]},
    }

    scrubbed = json.dumps(before_send(event, {}))

    assert "AbC-123" not in scrubbed
    assert "/orders/[token]/pay/" in scrubbed
