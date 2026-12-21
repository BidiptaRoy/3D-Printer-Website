"""Staff login: password plus a code from an authenticator app, setup, and backup codes."""

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.urls import reverse
from django_otp.oath import totp
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
from django_otp.plugins.otp_totp.models import TOTPDevice

pytestmark = pytest.mark.django_db

PASSWORD = "correct horse battery staple"
LOGIN = reverse("admin:login")
SETUP = reverse("admin:two_factor_setup")
INDEX = reverse("admin:index")
BOARD = reverse("production:board")


@pytest.fixture
def staff():
    return get_user_model().objects.create_superuser("owner", "owner@example.com", PASSWORD)


@pytest.fixture
def app(staff) -> TOTPDevice:
    return TOTPDevice.objects.create(user=staff, name="Authenticator app", confirmed=True)


@pytest.fixture
def backup(staff) -> StaticDevice:
    device = StaticDevice.objects.create(user=staff, name="Backup codes")
    for token in ("backup12", "unused99"):
        device.token_set.create(token=token)
    return device


def app_code(device) -> str:
    return f"{totp(device.bin_key):06d}"


def log_in(client, code="", password=PASSWORD, to=INDEX, **extra):
    data = {"username": "owner", "password": password, "otp_token": code, "next": to}
    return client.post(LOGIN, data, **extra)


def is_logged_in(client) -> bool:
    return "_auth_user_id" in client.session


# ---------- Logging in ----------


def test_the_password_alone_is_refused_once_an_app_is_set_up(client, app):
    response = log_in(client)

    assert response.status_code == 200
    assert "Enter the code from your authenticator app" in response.content.decode()
    assert not is_logged_in(client)


@pytest.mark.parametrize("page", [INDEX, BOARD])
def test_password_and_app_code_open_the_admin_and_the_dashboard(client, app, page):
    response = log_in(client, app_code(app), to=page)

    assert response.url == page
    assert client.get(page).status_code == 200


def test_a_wrong_code_is_refused(client, app):
    wrong = f"{(totp(app.bin_key) + 1) % 1_000_000:06d}"

    response = log_in(client, wrong)

    assert "didn&#x27;t work" in response.content.decode()
    assert not is_logged_in(client)


def test_a_code_is_refused_with_the_wrong_password(client, app):
    assert log_in(client, app_code(app), password="wrong password here").status_code == 200
    assert not is_logged_in(client)


def test_an_app_code_works_only_once(client, app):
    code = app_code(app)
    assert log_in(client, code).status_code == 302
    client.logout()

    log_in(client, code)  # someone who saw it typed

    assert not is_logged_in(client)


def test_a_backup_code_works_once_however_its_typed(client, app, backup):
    assert log_in(client, " BACKUP12 ").status_code == 302
    client.logout()

    log_in(client, "backup12")

    assert not is_logged_in(client)


@pytest.mark.parametrize("page", [INDEX, BOARD])
def test_a_session_without_the_second_step_gets_nothing(client, staff, app, page):
    client.force_login(staff)

    response = client.get(page)

    assert response.status_code == 302
    assert response.url.startswith(LOGIN)


def test_wrong_codes_count_toward_the_lockout(client, app):
    for _ in range(5):
        response = log_in(client, "000000")

    assert response.status_code == 429
    assert log_in(client, app_code(app)).status_code == 429  # even the right details
    assert not is_logged_in(client)


def test_the_login_and_setup_pages_keep_the_strict_csp(client, staff):
    responses = [client.get(LOGIN)]
    client.force_login(staff)
    responses.append(client.get(SETUP))

    for response in responses:
        assert response.status_code == 200
        assert "unsafe-inline" not in response["Content-Security-Policy"]


# ---------- The first login: setting up the app ----------


@pytest.mark.parametrize("page", [INDEX, BOARD])
def test_a_new_account_lands_on_setup_and_nowhere_else(client, staff, page):
    response = log_in(client, to=page, follow=True)

    assert response.redirect_chain[-1][0] == SETUP
    for closed in (INDEX, BOARD, reverse("admin:orders_order_changelist")):
        assert client.get(closed).status_code == 302


def test_setup_shows_the_same_code_until_its_confirmed(client, staff):
    client.force_login(staff)

    content = client.get(SETUP).content.decode()
    client.get(SETUP)

    assert 'src="data:image/svg+xml;base64,' in content
    device = TOTPDevice.objects.get(user=staff)  # still one: a half-finished scan works
    assert not device.confirmed
    assert settings.BRAND_NAME.replace(" ", "%20") in device.config_url


def test_setup_turns_it_on_and_shows_backup_codes_once(client, staff):
    client.force_login(staff)
    client.get(SETUP)
    device = TOTPDevice.objects.get(user=staff)

    response = client.post(SETUP, {"code": app_code(device)})

    device.refresh_from_db()
    assert device.confirmed
    tokens = set(StaticToken.objects.filter(device__user=staff).values_list("token", flat=True))
    assert len(tokens) == 10
    content = response.content.decode()
    assert all(token in content for token in tokens)
    assert client.get(BOARD).status_code == 200
    assert client.get(SETUP).url == INDEX  # never shown again


def test_setup_rejects_a_wrong_code(client, staff):
    client.force_login(staff)
    client.get(SETUP)
    device = TOTPDevice.objects.get(user=staff)

    wrong = f"{(totp(device.bin_key) + 1) % 1_000_000:06d}"
    response = client.post(SETUP, {"code": wrong})

    assert "didn&#x27;t work" in response.content.decode()
    device.refresh_from_db()
    assert not device.confirmed
    assert not StaticDevice.objects.exists()


def test_setup_is_closed_to_an_enrolled_account_without_its_code(client, staff, app):
    client.force_login(staff)  # the password only

    assert client.get(SETUP).url == LOGIN
    assert client.post(SETUP, {"code": "123456"}).url == LOGIN
    assert TOTPDevice.objects.count() == 1


def test_setup_needs_a_staff_login(client):
    assert client.get(SETUP).url == LOGIN
    client.force_login(get_user_model().objects.create_user("customer", password=PASSWORD))
    assert client.get(SETUP).url == LOGIN


# ---------- A lost phone (docs/LAUNCH_GUIDE.md, 5.2) ----------


def test_a_new_phone_after_signing_in_with_a_backup_code(client, staff, app, backup):
    assert log_in(client, "backup12").status_code == 302
    # The old phone, removed under "TOTP devices".
    delete = reverse("admin:otp_totp_totpdevice_delete", args=[app.pk])
    client.post(delete, {"post": "yes"})
    assert not TOTPDevice.objects.exists()

    client.get(SETUP)
    new_phone = TOTPDevice.objects.get()
    response = client.post(SETUP, {"code": app_code(new_phone)})

    assert "Save your backup codes" in response.content.decode()
    assert client.get(BOARD).status_code == 200
    tokens = StaticToken.objects.values_list("token", flat=True)
    assert len(tokens) == 10
    assert "unused99" not in tokens  # the old codes stopped working


def test_the_command_makes_a_code_when_there_are_none_left(client, app, capsys):
    call_command("addstatictoken", "owner")
    code = capsys.readouterr().out.strip()

    assert log_in(client, code).status_code == 302
    assert client.get(INDEX).status_code == 200


def test_device_secrets_are_never_shown_in_the_admin(admin_client, app, backup):
    pages = [
        reverse("admin:otp_totp_totpdevice_change", args=[app.pk]),
        reverse("admin:otp_static_staticdevice_change", args=[backup.pk]),
    ]

    for page in pages:
        content = admin_client.get(page).content.decode()
        assert app.key not in content
        assert "backup12" not in content
