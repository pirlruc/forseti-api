"""JWKS cache with 1-hour TTL, refresh cooldown, and bounded use of stale keys."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import httpx
from jwt import PyJWK
from jwt.exceptions import PyJWTError

from forseti.jsonutil import loads_object

_DEFAULT_TTL_SECONDS = 3600.0
_DEFAULT_REFRESH_COOLDOWN_SECONDS = 60.0
_MAX_STALE_SECONDS = 86_400.0
_FETCH_TIMEOUT_SECONDS = 5.0


class JwksError(RuntimeError):
    """Raised when a signing key cannot be returned."""


class JwksUnavailableError(JwksError):
    """Raised when the key set cannot be loaded, so no token can be judged."""


def _parse_jwk_entries(raw_keys: list[object]) -> dict[str, PyJWK]:
    """Parse usable JWK entries keyed by kid, skipping the rest.

    Args:
        raw_keys: List of JWK JSON entries.

    Returns:
        Dictionary mapping kid to PyJWK.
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
        except (PyJWTError, ValueError, TypeError, KeyError):
            continue
    return parsed


class JwksCache:
    """Thread-safe in-process JWKS cache backed by httpx."""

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
        self._lock = threading.Lock()
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at: float | None = None
        self._attempted_at: float | None = None
        self._failure: JwksUnavailableError | None = None

    def _download(self) -> dict[str, PyJWK]:
        """Download and parse JWKS keys from the configured URL.

        Returns:
            Non-empty mapping from kid to key.

        Raises:
            JwksUnavailableError: When the fetch fails or returns no usable key.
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
            raise JwksUnavailableError("jwks_fetch_failed") from exc
        if not isinstance(raw, dict):
            raise JwksUnavailableError("jwks_invalid_payload")
        raw_keys = raw.get("keys")
        if not isinstance(raw_keys, list):
            raise JwksUnavailableError("jwks_missing_keys")
        keys = _parse_jwk_entries(raw_keys)
        if not keys:
            raise JwksUnavailableError("jwks_no_usable_keys")
        return keys

    def _refresh(self) -> None:
        """Replace the key set unless the last attempt is inside the cooldown.

        A failure keeps the previous keys and is remembered for the cooldown.
        """
        now = self._monotonic()
        if self._attempted_at is not None and now - self._attempted_at < self._cooldown:
            return
        self._attempted_at = now
        try:
            self._keys = self._download()
        except JwksUnavailableError as exc:
            self._failure = exc
            return
        self._fetched_at = now
        self._failure = None

    def _age(self) -> float:
        """Return seconds since the last successful fetch.

        Returns:
            Age in seconds, or infinity when nothing was fetched yet.
        """
        if self._fetched_at is None:
            return float("inf")
        return self._monotonic() - self._fetched_at

    def _cached(self, kid: str, max_age: float) -> PyJWK | None:
        """Look up a key when the cached set is young enough.

        Args:
            kid: Key identifier.
            max_age: Oldest acceptable key set in seconds.

        Returns:
            Matching key or None.
        """
        return self._keys.get(kid) if self._age() < max_age else None

    def get_signing_key(self, kid: str) -> PyJWK:
        """Look up a signing key by kid, refreshing on expiry or a miss if allowed.

        Args:
            kid: JWT header key identifier.

        Returns:
            Matching PyJWK signing key.

        Raises:
            JwksUnavailableError: When the key set cannot be loaded.
            JwksError: When the current key set does not contain the key.
        """
        found = self._cached(kid, self._ttl)
        if found is not None:
            return found
        with self._lock:
            found = self._cached(kid, self._ttl)
            if found is not None:
                return found
            self._refresh()
            found = self._cached(kid, self._ttl + _MAX_STALE_SECONDS)
            failure = self._failure
        if found is not None:
            return found
        if failure is not None:
            raise JwksUnavailableError(str(failure)) from failure
        raise JwksError("unknown_kid")
