"""Sentry error reports, with customers' private order links removed."""

import re

import sentry_sdk

# The secret part of /orders/<token>/…: whoever has it can open the order.
_ORDER_TOKEN = re.compile(r"(/orders/)[A-Za-z0-9_-]{20,}")


def _scrub(value):
    if isinstance(value, str):
        return _ORDER_TOKEN.sub(r"\1[token]", value)
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_scrub(item) for item in value]
    return value


def before_send(event, hint):
    return _scrub(event)


def before_breadcrumb(crumb, hint):
    return _scrub(crumb)


def init_sentry(dsn: str, *, release: str = "") -> None:
    """Off when there's no DSN. Errors only (no performance tracing), to stay on the free plan."""
    if not dsn:
        return
    sentry_sdk.init(
        dsn=dsn,
        release=release or None,
        environment="production",
        send_default_pii=False,
        max_request_body_size="never",  # form posts hold names, addresses and emails
        # Local variables in a traceback can hold an address or a customer's email.
        include_local_variables=False,
        traces_sample_rate=0,
        before_send=before_send,
        before_breadcrumb=before_breadcrumb,
    )
