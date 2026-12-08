"""JWKS cache with 1-hour TTL and debounced unknown-kid refresh."""

from __future__ import annotations

import time
from collections.abc import Callable

import httpx
from jwt import PyJWK

from forseti.jsonutil import loads_object

_DEFAULT_TTL_SECONDS = 3600.0
_DEFAULT_REFRESH_COOLDOWN_SECONDS = 60.0
_FETCH_TIMEOUT_SECONDS = 5.0


class JwksError(RuntimeError):
    """Raised when JWKS retrieval fails or a key ID cannot be found."""


def _parse_jwk_entries(raw_keys: list[object]) -> dict[str, PyJWK]:
    """Parse JWK entries keyed by kid.

    Args:
        raw_keys: List of JWK JSON entries.

    Returns:
        Dictionary mapping kid to PyJWK.

    Raises:
        JwksError: When a keyed JWK object cannot be parsed.
    """
    parsed: dict[str, PyJWK] = {}
    for entry in raw_keys:
        if not isinstance(entry, dict):
            continue
        kid = entry.get("kid")
        if not isinstance(kid, str) or not kid:
            continue
        try:
            parsed[kid] = PyJWK.from_dict(entry)
        except Exception as exc:
            raise JwksError("jwks_invalid_key") from exc
    return parsed


class JwksCache:
    """Thread-safe-enough in-process JWKS cache backed by httpx."""

    def __init__(
        self,
        jwks_url: str,
        *,
        ttl_seconds: float = _DEFAULT_TTL_SECONDS,
        refresh_cooldown_seconds: float = _DEFAULT_REFRESH_COOLDOWN_SECONDS,
        monotonic: Callable[[], float] = time.monotonic,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = jwks_url
        self._ttl = ttl_seconds
        self._cooldown = refresh_cooldown_seconds
        self._monotonic = monotonic
        self._transport = transport
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at: float | None = None

    def _fetch(self) -> None:
        """Download and parse JWKS keys from the configured URL.

        Raises:
            JwksError: When HTTP fetch fails or payload is malformed.
        """
        try:
            with httpx.Client(
                timeout=_FETCH_TIMEOUT_SECONDS,
                transport=self._transport,
                follow_redirects=False,
            ) as client:
                response = client.get(self._url)
                response.raise_for_status()
                raw = loads_object(response.content)
        except (httpx.HTTPError, ValueError) as exc:
            raise JwksError("jwks_fetch_failed") from exc

        if not isinstance(raw, dict):
            raise JwksError("jwks_invalid_payload")
        raw_keys = raw.get("keys")
        if not isinstance(raw_keys, list):
            raise JwksError("jwks_missing_keys")

        self._keys = _parse_jwk_entries(raw_keys)
        self._fetched_at = self._monotonic()

    def get_signing_key(self, kid: str) -> PyJWK:
        """Look up a signing key by kid, refreshing once on cache miss if allowed.

        Args:
            kid: JWT header key identifier.

        Returns:
            Matching PyJWK signing key.

        Raises:
            JwksError: When key cannot be found after permitted refresh.
        """
        now = self._monotonic()
        stale = self._fetched_at is None or (now - self._fetched_at) >= self._ttl
        if stale:
            self._fetch()
        found = self._keys.get(kid)
        if found is not None:
            return found

        can_refetch = (
            self._fetched_at is None or (self._monotonic() - self._fetched_at) >= self._cooldown
        )
        if can_refetch:
            self._fetch()
            found = self._keys.get(kid)
            if found is not None:
                return found

        raise JwksError("unknown_kid")
