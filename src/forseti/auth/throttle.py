"""Per-IP login rate limit and exponential per-username lockout."""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timedelta

_WINDOW = timedelta(seconds=60)
_IP_LIMIT = 5
_LOCK_AFTER = 5
_CAP_MINUTES = 60


class LoginThrottle:
    """In-process login attempt limiter and lockout tracker."""

    def __init__(self, now: Callable[[], datetime]) -> None:
        self._now = now
        self._lock = threading.Lock()
        self._hits: dict[str, list[datetime]] = defaultdict(list)
        self._failures: dict[str, int] = {}
        self._locked_until: dict[str, datetime] = {}

    def _prune_stale_hits(self, now: datetime) -> None:
        """Evict expired IP hit buckets when the map grows past 1024 entries."""
        if len(self._hits) <= 1024:
            return
        stale = [
            key for key, stamps in self._hits.items() if not any(now - s < _WINDOW for s in stamps)
        ]
        for key in stale:
            del self._hits[key]

    def ip_blocked(self, ip: str) -> bool:
        """Record an IP login attempt and report whether it exceeded the rate limit.

        Args:
            ip: Client IP address string.

        Returns:
            True when the IP has already hit the per-minute ceiling.
        """
        now = self._now()
        with self._lock:
            self._prune_stale_hits(now)
            recent = [stamp for stamp in self._hits[ip] if now - stamp < _WINDOW]
            self._hits[ip] = recent
            if len(recent) >= _IP_LIMIT:
                return True
            recent.append(now)
            return False

    def locked_until(self, username: str) -> datetime | None:
        """Return active lockout timestamp for username, if any.

        Args:
            username: Account username.

        Returns:
            Lock expiry datetime when currently locked, otherwise None.
        """
        with self._lock:
            until = self._locked_until.get(username.casefold())
            if until is None or until <= self._now():
                return None
            return until

    def record_failure(self, username: str) -> datetime | None:
        """Record a failed login and lock exponentially after five failures.

        Args:
            username: Account username.

        Returns:
            Lock expiry datetime when the account is now locked, otherwise None.
        """
        key = username.casefold()
        with self._lock:
            count = self._failures.get(key, 0) + 1
            self._failures[key] = count
            if count < _LOCK_AFTER:
                return None
            shift = min(count - _LOCK_AFTER, 6)
            minutes = min(_CAP_MINUTES, 1 << shift)
            until = self._now() + timedelta(minutes=minutes)
            self._locked_until[key] = until
            return until

    def clear(self, username: str) -> None:
        """Clear recorded failures and lock state after successful login.

        Args:
            username: Account username.
        """
        key = username.casefold()
        self._failures.pop(key, None)
        self._locked_until.pop(key, None)
