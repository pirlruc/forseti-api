"""Forwarded client addresses are believed only from configured proxies."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import Request

from forseti.auth.client_address import client_ip
from forseti.auth.startup import StartupRefusal, check_runtime
from forseti.settings import DEFAULT_OIDC_JWKS_URL, Settings
from tests.conftest import build_test_settings


def _request(peer: str, **headers: str) -> Request:
    """Build a request from a peer address with forwarding headers.

    Args:
        peer: TCP peer address.
        **headers: Headers, with underscores for hyphens.

    Returns:
        Starlette request.
    """
    raw = [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]
    return Request({
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": raw,
        "client": (peer, 1),
    })


@pytest.mark.parametrize(
    ("peer", "xff", "expected"),
    [
        ("10.0.0.2", "198.51.100.1, 203.0.113.9", "203.0.113.9"),
        ("10.0.0.2", "198.51.100.1, 203.0.113.9, 10.0.0.3", "203.0.113.9"),
        ("::ffff:10.0.0.2", "203.0.113.9", "203.0.113.9"),
        ("10.0.0.2", "10.0.0.3", "10.0.0.3"),
        ("10.0.0.2", "not-an-address", "10.0.0.2"),
        ("192.168.1.50", "203.0.113.9", "192.168.1.50"),
        ("testclient", "203.0.113.9", "testclient"),
    ],
)
def test_forwarded_for_is_read_from_the_trusted_end(
    tmp_path: Path, peer: str, xff: str, expected: str
) -> None:
    """The rightmost untrusted hop is the client; untrusted peers speak for themselves."""
    settings = build_test_settings(tmp_path, trusted_proxies="10.0.0.0/8")
    assert client_ip(_request(peer, x_forwarded_for=xff), settings) == expected


def test_untrusted_peer_cannot_set_cloudflare_header(tmp_path: Path) -> None:
    """CF-Connecting-IP is ignored unless the peer is a configured proxy."""
    settings = build_test_settings(tmp_path, trusted_proxies="10.0.0.2")
    spoofed = _request("192.168.1.50", cf_connecting_ip="203.0.113.9")
    assert client_ip(spoofed, settings) == "192.168.1.50"
    tunnelled = _request("10.0.0.2", cf_connecting_ip="203.0.113.9")
    assert client_ip(tunnelled, settings) == "203.0.113.9"


def test_legacy_flag_ignores_client_supplied_prefix(tmp_path: Path) -> None:
    """The old boolean still works but reads the hop the proxy appended."""
    settings = build_test_settings(tmp_path, trusted_proxy=True)
    request = _request("10.0.0.2", x_forwarded_for="198.51.100.1, 203.0.113.9")
    assert client_ip(request, settings) == "203.0.113.9"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"trusted_proxies": "10.0.0.0/8,nonsense"}, "invalid_trusted_proxies"),
        ({"session_secret": "replace-with-32-plus-byte-random-secret"}, "placeholder_secret"),
    ],
)
def test_startup_refuses_unsafe_values(overrides: dict[str, str], reason: str) -> None:
    """A malformed proxy list or the example secret stops startup."""
    values: dict[str, object] = {
        "oidc_audience": "https://a.example",
        "oidc_jwks_url": DEFAULT_OIDC_JWKS_URL,
        "session_secret": "x" * 32,
        **overrides,
    }
    with pytest.raises(StartupRefusal) as caught:
        check_runtime(Settings.model_validate(values))
    assert caught.value.reason == reason
