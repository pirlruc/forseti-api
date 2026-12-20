"""The JWKS cache keeps working through outages, bad keys, and parallel calls."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
from sqlalchemy import Engine

from conftest import MutableJwksHandler, OidcKeyPair
from forseti.oidc.jwks import JwksCache, JwksError
from support import make_client, make_payload, post_report


def _cache(handler: MutableJwksHandler, clock: list[float], cooldown: float = 60.0) -> JwksCache:
    """Build a cache over a controllable endpoint and clock.

    Args:
        handler: JWKS endpoint double.
        clock: Single-item mutable clock.
        cooldown: Refresh cooldown in seconds.

    Returns:
        Configured cache.
    """
    return JwksCache(
        "https://jwks.invalid",
        refresh_cooldown_seconds=cooldown,
        monotonic=lambda: clock[0],
        transport=httpx.MockTransport(handler.handle),
    )


def test_one_bad_key_does_not_hide_good_ones(primary_keypair: OidcKeyPair) -> None:
    """An unparseable entry is skipped."""
    handler = MutableJwksHandler([{"kid": "broken", "kty": "X"}, primary_keypair.jwk])
    assert _cache(handler, [0.0]).get_signing_key("key-1").key_id == "key-1"


def test_stale_keys_serve_for_a_bounded_time(primary_keypair: OidcKeyPair) -> None:
    """An endpoint outage is bridged by cached keys, then refused."""
    handler = MutableJwksHandler([primary_keypair.jwk])
    clock = [0.0]
    cache = _cache(handler, clock)
    cache.get_signing_key("key-1")
    handler.fail_next = True
    clock[0] = 4000.0
    assert cache.get_signing_key("key-1").key_id == "key-1"
    clock[0] = 3600.0 * 48
    with pytest.raises(JwksError):
        cache.get_signing_key("key-1")


def test_failed_fetch_starts_the_cooldown() -> None:
    """A failing endpoint is asked once per cooldown, not once per request."""
    handler = MutableJwksHandler([])
    handler.fail_next = True
    clock = [0.0]
    cache = _cache(handler, clock)
    for _ in range(5):
        with pytest.raises(JwksError):
            cache.get_signing_key("key-1")
    assert handler.request_count == 1
    clock[0] = 61.0
    with pytest.raises(JwksError):
        cache.get_signing_key("key-1")
    assert handler.request_count == 2


def test_parallel_misses_share_one_fetch(primary_keypair: OidcKeyPair) -> None:
    """Concurrent first requests trigger one download."""
    calls: list[int] = []
    lock = threading.Lock()

    def _slow(_request: httpx.Request) -> httpx.Response:
        with lock:
            calls.append(1)
        time.sleep(0.1)
        return httpx.Response(200, json={"keys": [primary_keypair.jwk]})

    cache = JwksCache("https://jwks.invalid", transport=httpx.MockTransport(_slow))
    with ThreadPoolExecutor(8) as pool:
        keys = list(pool.map(cache.get_signing_key, ["key-1"] * 8))
    assert len(keys) == 8 and len(calls) == 1


def test_key_outage_is_retryable_for_clients(
    clean_db: Engine, primary_keypair: OidcKeyPair, web_root: Path
) -> None:
    """Without any key the API answers 503, not 401."""
    client = make_client(clean_db, web_root)
    resp = post_report(client, primary_keypair, make_payload([]))
    assert resp.status_code == 503 and "jwks_unavailable" in resp.text
