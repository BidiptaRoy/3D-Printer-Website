"""Request helpers."""

import ipaddress

from django.conf import settings


def client_ip(request) -> str:
    """The visitor's IP, for rate limits and login lockouts.

    Behind a reverse proxy (Render), REMOTE_ADDR is the proxy. Set TRUSTED_PROXY_COUNT to the
    number of proxies in front of the app; the client IP is then read that many entries from
    the right of X-Forwarded-For, where a client can't spoof it. Anything that isn't a valid
    IP address (a misconfigured count, an `ip:port` entry) falls back to REMOTE_ADDR.
    """
    proxies = settings.TRUSTED_PROXY_COUNT
    if proxies:
        forwarded = [ip.strip() for ip in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")]
        forwarded = [ip for ip in forwarded if ip]
        if len(forwarded) >= proxies:
            try:
                return str(ipaddress.ip_address(forwarded[-proxies]))
            except ValueError:
                pass
    return request.META["REMOTE_ADDR"]


def axes_client_ip(request) -> str | None:
    """`client_ip` for django-axes, which also sees logins made outside a real request (the
    test client's force_login, scripts) that have no REMOTE_ADDR."""
    if "REMOTE_ADDR" not in request.META:
        return None
    return client_ip(request)
