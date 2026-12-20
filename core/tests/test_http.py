from django.test import RequestFactory

from core.http import client_ip


def request_with(**meta):
    return RequestFactory().get("/", REMOTE_ADDR="10.0.0.1", **meta)


def test_uses_remote_addr_without_proxies(settings):
    settings.TRUSTED_PROXY_COUNT = 0

    assert client_ip(request_with(HTTP_X_FORWARDED_FOR="203.0.113.9")) == "10.0.0.1"


def test_reads_forwarded_for_from_the_right_behind_a_proxy(settings):
    settings.TRUSTED_PROXY_COUNT = 1

    # The client can prepend anything; the proxy appends the address it actually saw.
    request = request_with(HTTP_X_FORWARDED_FOR="198.51.100.66, 203.0.113.9")

    assert client_ip(request) == "203.0.113.9"


def test_ignores_a_forwarded_entry_that_is_not_an_ip(settings):
    settings.TRUSTED_PROXY_COUNT = 2

    request = request_with(HTTP_X_FORWARDED_FOR="garbage, 203.0.113.9")

    assert client_ip(request) == "10.0.0.1"


def test_falls_back_to_remote_addr_when_header_is_missing(settings):
    settings.TRUSTED_PROXY_COUNT = 1

    assert client_ip(request_with()) == "10.0.0.1"
