"""The staff site: password plus a second factor. The production dashboard uses it too
(production/urls.py), and so does the check for staff uploads (uploads/views.py).

Staff sign in with their password and a code from their authenticator app, or one of their
one-time backup codes. A staff account with no authenticator yet gets in with its password only
as far as the setup page, which links one and hands out the backup codes.
"""

import base64
import re

import qrcode
import qrcode.image.svg
from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.signals import user_login_failed
from django.db import transaction
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django_otp import login as otp_login
from django_otp import user_has_device
from django_otp.admin import OTPAdminSite
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
from django_otp.plugins.otp_totp.models import TOTPDevice

# Authenticator apps show 6 digits; anything else typed in the code box is a backup code.
APP_CODE = re.compile(r"^\d{6}$")
BACKUP_CODE_COUNT = 10
APP_DEVICE_NAME = "Authenticator app"
BACKUP_DEVICE_NAME = "Backup codes"


class TwoFactorLoginForm(AdminAuthenticationForm):
    otp_token = forms.CharField(
        label="Code",
        required=False,
        max_length=16,
        help_text="The 6-digit code from your authenticator app, or one of your backup codes.",
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code"}),
    )

    error_messages = {
        **AdminAuthenticationForm.error_messages,
        "code_required": "Enter the code from your authenticator app, or a backup code.",
        "invalid_code": "That code didn't work. Check it and try again.",
        "code_throttled": "Too many wrong codes. Wait a minute, then try again.",
    }

    def clean(self):
        cleaned_data = super().clean()  # the password (and django-axes' lockout) come first
        user = self.get_user()
        if user is not None and user_has_device(user):
            token = "".join(cleaned_data.get("otp_token", "").split())
            # django_otp's user_logged_in handler records this device in the session.
            user.otp_device = self._verify(user, token)
        return cleaned_data

    def _verify(self, user, token: str):
        if not token:
            self._fail("code_required")
        # One device is chosen from the code's shape and only that one is tried, so a wrong
        # app code never counts against the backup codes' throttle (or the reverse).
        model = TOTPDevice if APP_CODE.match(token) else StaticDevice
        if model is StaticDevice:
            token = token.lower()  # backup codes are stored lowercase; accept them as printed
        with transaction.atomic():
            devices = model.objects.devices_for_user(user, confirmed=True).select_for_update()
            device = devices.first()
            allowed = device is not None and device.verify_is_allowed()[0]
            verified = allowed and device.verify_token(token)
        # Failures are raised outside the transaction so django-axes' record of them isn't
        # rolled back with it.
        if device is not None and not allowed:
            self._fail("code_throttled")
        if not verified:
            self._fail("invalid_code")
        return device

    def _fail(self, code: str):
        # A right password with a wrong code is still a failed login: django-axes counts it.
        user_login_failed.send(
            sender=__name__,
            credentials={"username": self.cleaned_data.get("username")},
            request=self.request,
        )
        raise forms.ValidationError(self.error_messages[code], code=code)


def _qr_data_uri(url: str) -> str:
    """The QR code as a data: image (allowed by the CSP's img-src), with a white background
    so it scans in the admin's dark theme too."""
    svg = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathFillImage, box_size=8)
    encoded = base64.b64encode(svg.to_string()).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


class AppCodeForm(forms.Form):
    code = forms.CharField(
        label="Code from the app",
        max_length=6,
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}),
    )


class SecureAdminSite(OTPAdminSite):
    """Django's admin, open only to staff verified by a second factor (OTPAdminSite).

    `has_permission(request)` is the one answer to "is this signed-in staff?". A check of
    `user.is_staff` alone would let in someone who only knows the password.
    """

    login_form = TwoFactorLoginForm
    login_template = "admin/login_2fa.html"

    def __init__(self, name="admin"):
        super().__init__(name)  # OTPAdminSite's default name, "otpadmin", would rename the URLs

    def get_urls(self):
        return [
            path("two-factor/setup/", self.two_factor_setup, name="two_factor_setup"),
            *super().get_urls(),
        ]

    @staticmethod
    def _is_staff(user) -> bool:
        return user.is_authenticated and user.is_active and user.is_staff

    def _needs_first_setup(self, user) -> bool:
        return self._is_staff(user) and not user_has_device(user, confirmed=True)

    def _can_set_up(self, request) -> bool:
        """A first setup (no second factor at all), or a new phone: signed in with a backup
        code and no authenticator app left on the account."""
        user = request.user
        if not self._is_staff(user):
            return False
        if TOTPDevice.objects.filter(user=user, confirmed=True).exists():
            return False
        return user.is_verified() or not user_has_device(user, confirmed=True)

    @method_decorator(never_cache)
    def login(self, request, extra_context=None):
        # Signed in with a password but no authenticator yet: the setup page is the only way on.
        if request.method == "GET" and self._needs_first_setup(request.user):
            return redirect("admin:two_factor_setup")
        return super().login(request, extra_context)

    @method_decorator(never_cache)
    @method_decorator(csrf_protect)
    def two_factor_setup(self, request):
        """Link an authenticator app to a staff account that has none, then show backup codes.

        Reachable before an account has any second factor, or after signing in with a backup
        code and deleting the lost phone under "TOTP devices".
        """
        user = request.user
        if not self._can_set_up(request):
            return redirect("admin:index" if self.has_permission(request) else "admin:login")

        # The same unconfirmed device across reloads, so the QR code doesn't change under the user.
        device = TOTPDevice.objects.filter(user=user, confirmed=False).first()
        if device is None:
            device = TOTPDevice.objects.create(user=user, name=APP_DEVICE_NAME, confirmed=False)

        form = AppCodeForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            with transaction.atomic():
                locked = TOTPDevice.objects.select_for_update().get(pk=device.pk)
                allowed, _ = locked.verify_is_allowed()
                verified = allowed and locked.verify_token(form.cleaned_data["code"])
            if verified:
                backup_codes = self._confirm_setup(user, locked)
                otp_login(request, locked)
                context = {
                    **self.each_context(request),
                    "title": "Save your backup codes",
                    "backup_codes": backup_codes,
                }
                return TemplateResponse(request, "admin/two_factor_codes.html", context)
            form.add_error("code", "That code didn't work. Check the app and try again.")

        context = {
            **self.each_context(request),
            "title": "Set up two-factor login",
            "form": form,
            "qr_code": _qr_data_uri(device.config_url),
            "secret": base64.b32encode(device.bin_key).decode("ascii"),
        }
        return TemplateResponse(request, "admin/two_factor_setup.html", context)

    @staticmethod
    def _confirm_setup(user, device: TOTPDevice) -> list[str]:
        with transaction.atomic():
            device.confirmed = True
            device.save(update_fields=["confirmed"])
            TOTPDevice.objects.filter(user=user, confirmed=False).delete()
            # New codes replace any old ones (a new phone after a lost one).
            StaticDevice.objects.filter(user=user).delete()
            backup = StaticDevice.objects.create(user=user, name=BACKUP_DEVICE_NAME)
            codes = [StaticToken.random_token() for _ in range(BACKUP_CODE_COUNT)]
            StaticToken.objects.bulk_create(StaticToken(device=backup, token=c) for c in codes)
        return codes
