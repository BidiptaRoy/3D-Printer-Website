"""Spam checks for public forms: a honeypot on every form, Turnstile where something is created.

Forms mix in `HoneypotMixin` and, for Turnstile, `TurnstileMixin` (which needs the request,
passed as `request=`). Templates render the honeypot with `core/_honeypot.html` and the widget
with `core/_turnstile.html`; both skip the generic field loops (`field.field.is_spam_check`).
"""

from django import forms
from django.conf import settings
from django.utils.html import format_html

from core import turnstile
from core.http import client_ip

SPAM_MESSAGE = "Something went wrong with your submission. Please try again."
# A name browser/password-manager autofill doesn't recognize (unlike "website" or "url"), so
# only bots that fill every field trip it.
HONEYPOT_FIELD = "hp_reference"


class HoneypotMixin(forms.Form):
    """A text field people never see (hidden by CSS) that naive bots fill in."""

    hp_reference = forms.CharField(
        required=False,
        label="Leave this field empty",
        widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields[HONEYPOT_FIELD].is_spam_check = True

    def clean(self):
        cleaned = super().clean()
        if cleaned.get(HONEYPOT_FIELD):
            raise forms.ValidationError(SPAM_MESSAGE, code="spam")
        return cleaned


class TurnstileWidget(forms.Widget):
    """Cloudflare's script fills this div and adds the token input (`cf-turnstile-response`)."""

    def render(self, name, value, attrs=None, renderer=None):
        return format_html(
            '<div class="cf-turnstile" data-sitekey="{}" data-theme="light" '
            'data-response-field-name="{}"></div>',
            settings.TURNSTILE_SITE_KEY,
            turnstile.TOKEN_FIELD,
        )

    def value_from_datadict(self, data, files, name):
        return data.get(turnstile.TOKEN_FIELD, "")


class TurnstileMixin(forms.Form):
    """Requires a Turnstile token that Cloudflare confirms for this visitor's IP."""

    turnstile = forms.CharField(required=False, label="Spam check", widget=TurnstileWidget)

    def __init__(self, *args, request, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.fields["turnstile"].is_spam_check = True

    def clean(self):
        cleaned = super().clean()
        # Only ask Cloudflare once everything else is valid: a token can be used only once.
        if not self.errors and not turnstile.verify(
            cleaned.get("turnstile", ""), client_ip(self.request)
        ):
            raise forms.ValidationError(
                "We couldn't confirm you're not a robot. Please try again.", code="turnstile"
            )
        return cleaned
