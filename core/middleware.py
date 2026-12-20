"""Request middleware."""

import time
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponse, HttpResponsePermanentRedirect
from django.http.request import split_domain_port, validate_host
from django.shortcuts import redirect

HEALTH_CHECK_PATH = "/healthz/"
LAST_SEEN_KEY = "admin_last_seen"
# Refresh the timestamp at most this often, so not every staff request writes the session.
REFRESH_SECONDS = 60


class HealthCheckMiddleware:
    """Render's health check: 200 while the app is up.

    It deliberately doesn't touch the database. Render calls it every few seconds, and a query
    each time would keep Neon from ever scaling to zero and use up its free compute hours. A
    database that's unreachable at deploy time already fails the build, which runs `migrate`.

    First in MIDDLEWARE, so it answers before ALLOWED_HOSTS and the HTTPS redirect: Render's
    checker calls over plain HTTP with an internal Host.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path_info == HEALTH_CHECK_PATH:
            return HttpResponse("ok", content_type="text/plain")
        return self.get_response(request)


class CanonicalHostMiddleware:
    """Send GET and HEAD requests for any other host name (Render's *.onrender.com address,
    the www. one) to the same path and query on SITE_URL with a 301.

    Only GET and HEAD: a 301 turns a POST into a GET and drops its body, and Stripe doesn't
    follow redirects at all, so its webhook keeps working on whatever address it's registered.

    Off while DEBUG is on, or while SITE_URL's host isn't in ALLOWED_HOSTS (then it isn't a
    domain this site serves yet). An unknown host is refused (400) rather than redirected.
    """

    METHODS = ("GET", "HEAD")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        target = self._canonical_host()
        if target and request.method in self.METHODS:
            host, _ = split_domain_port(request.get_host())
            if host != target:
                return HttpResponsePermanentRedirect(settings.SITE_URL + request.get_full_path())
        return self.get_response(request)

    @staticmethod
    def _canonical_host() -> str:
        """SITE_URL's host name, or "" when the redirect is off."""
        if settings.DEBUG or not settings.SITE_URL:
            return ""
        host = urlsplit(settings.SITE_URL).hostname or ""  # already lowercase
        return host if host and validate_host(host, settings.ALLOWED_HOSTS) else ""


class NoIndexMiddleware:
    """Before launch (SITE_INDEXABLE off), ask search engines not to list any page."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not settings.SITE_INDEXABLE:
            response["X-Robots-Tag"] = "noindex, nofollow"
        return response


class AdminIdleTimeoutMiddleware:
    """Sign staff out after ADMIN_IDLE_TIMEOUT_MINUTES without a request to a staff page.

    Only staff pages count and are checked, so customers keep their longer session (the cart).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path_info.startswith("/" + settings.ADMIN_URL) and request.user.is_authenticated:
            now = time.time()
            last_seen = request.session.get(LAST_SEEN_KEY)
            idle = now - last_seen if last_seen is not None else 0
            if idle > settings.ADMIN_IDLE_TIMEOUT_MINUTES * 60:
                logout(request)
                return redirect("admin:login")
            if last_seen is None or idle > REFRESH_SECONDS:
                request.session[LAST_SEEN_KEY] = now
        return self.get_response(request)
