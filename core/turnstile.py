"""Cloudflare Turnstile spam check, verified server-side.

The widget (Cloudflare's api.js) adds a `cf-turnstile-response` token to the form; we POST it
to Cloudflare's siteverify endpoint. Any failure, including Cloudflare being unreachable,
rejects the submission: a spam check that fails open isn't one.
"""

import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

TOKEN_FIELD = "cf-turnstile-response"  # noqa: S105 - a form field name, not a secret
VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TIMEOUT_SECONDS = 10


def verify(token: str, ip: str) -> bool:
    if not token or not settings.TURNSTILE_SECRET_KEY:
        return False
    try:
        response = requests.post(
            VERIFY_URL,
            data={"secret": settings.TURNSTILE_SECRET_KEY, "response": token, "remoteip": ip},
            timeout=TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        result = response.json()
    except (requests.RequestException, ValueError):
        logger.exception("Turnstile verification request failed.")
        return False
    if not result.get("success"):
        logger.info("Turnstile rejected a token: %s", result.get("error-codes"))
        return False
    return True
