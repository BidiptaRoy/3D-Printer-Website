import time

import pytest
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.urls import reverse

from config.settings.base import _normalize_admin_url
from core.middleware import LAST_SEEN_KEY

STAFF = "/" + settings.ADMIN_URL
LOGIN = STAFF + "login/"


@pytest.mark.django_db
def test_default_admin_path_is_not_served(client):
    assert client.get("/admin/").status_code == 404


@pytest.mark.django_db
def test_staff_pages_need_a_login(client):
    response = client.get(STAFF)

    assert response.status_code == 302
    assert response.url.startswith(LOGIN)


@pytest.mark.django_db
def test_admin_loads_for_staff(admin_client):
    response = admin_client.get(STAFF)

    assert response.status_code == 200


@pytest.mark.django_db
def test_store_settings_opens_the_single_row(admin_client):
    response = admin_client.get(reverse("admin:core_storesettings_changelist"))

    assert response.url == reverse("admin:core_storesettings_change", args=[1])


@pytest.mark.django_db
def test_repeated_wrong_passwords_lock_the_login(client, admin_user):
    for _ in range(5):
        client.post(LOGIN, {"username": admin_user.username, "password": "wrong"})

    response = client.post(LOGIN, {"username": admin_user.username, "password": "password"})

    assert response.status_code == 429
    assert "Too many attempts" in response.content.decode()
    # Someone else's connection isn't locked out with them.
    elsewhere = client.post(
        LOGIN,
        {"username": admin_user.username, "password": "password"},
        REMOTE_ADDR="198.51.100.7",
    )
    assert elsewhere.status_code == 302


@pytest.mark.django_db
def test_idle_staff_are_signed_out(admin_client, settings):
    session = admin_client.session
    session[LAST_SEEN_KEY] = time.time() - settings.ADMIN_IDLE_TIMEOUT_MINUTES * 60 - 1
    session.save()

    assert admin_client.get(STAFF).url == LOGIN


@pytest.mark.parametrize("value", ["admin", "/admin/", "", "/"])
def test_staff_path_rejects_the_default_or_an_empty_one(value):
    with pytest.raises(ImproperlyConfigured):
        _normalize_admin_url(value)
