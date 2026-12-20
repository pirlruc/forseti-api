"""Per-IP login rate limit and exponential per-username lockout."""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

_WINDOW = timedelta(seconds=60)
_IP_LIMIT = 5
_LOCK_AFTER = 5
_CAP_MINUTES = 60
_PRUNE_ABOVE = 1024
_MAX_ACCOUNTS = 10_000
_FORGET_AFTER = timedelta(hours=24)


@dataclass
class _Failures:
    """Failed sign-ins for one submitted username, whether or not it exists."""

    count: int
    last: datetime
    locked_until: datetime | None = None


class LoginThrottle:
    """In-process login attempt limiter and lockout tracker."""

    def __init__(self, now: Callable[[], datetime]) -> None:
        self._now = now
        self._lock = threading.Lock()
        self._hits: dict[str, list[datetime]] = defaultdict(list)
        self._failures: dict[str, _Failures] = {}

    def _prune_stale_hits(self, now: datetime) -> None:
        """Evict expired IP hit buckets when the map grows past its threshold."""
        if len(self._hits) <= _PRUNE_ABOVE:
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

    def _prune_failures(self, now: datetime) -> None:
        """Forget old failures, then the oldest ones while the map is too large."""
        if len(self._failures) <= _PRUNE_ABOVE:
            return
        for key in [k for k, rec in self._failures.items() if now - rec.last >= _FORGET_AFTER]:
            del self._failures[key]
        # Records are re-inserted on every failure, so the first key is the oldest.
        while len(self._failures) >= _MAX_ACCOUNTS:
            del self._failures[next(iter(self._failures))]

    def tracked_accounts(self) -> int:
        """Return how many usernames have recorded failures.

        Returns:
            Number of tracked usernames.
        """
        with self._lock:
            return len(self._failures)

    def locked_until(self, username: str) -> datetime | None:
        """Return active lockout timestamp for username, if any.

        Args:
            username: Submitted username.

        Returns:
            Lock expiry datetime when currently locked, otherwise None.
        """
        with self._lock:
            record = self._failures.get(username.casefold())
            until = record.locked_until if record is not None else None
            return until if until is not None and until > self._now() else None

    def record_failure(self, username: str) -> datetime | None:
        """Record a failed login and lock exponentially after five failures.

        Args:
            username: Submitted username.

        Returns:
            Lock expiry datetime when the username is now locked, otherwise None.
        """
        key = username.casefold()
        now = self._now()
        with self._lock:
            self._prune_failures(now)
            record = self._failures.pop(key, None)
            if record is None or now - record.last >= _FORGET_AFTER:
                record = _Failures(count=0, last=now)
            record.count += 1
            record.last = now
            if record.count >= _LOCK_AFTER:
                shift = min(record.count - _LOCK_AFTER, 6)
                record.locked_until = now + timedelta(minutes=min(_CAP_MINUTES, 1 << shift))
            self._failures[key] = record
            return record.locked_until

    def clear(self, username: str) -> None:
        """Clear recorded failures and lock state after successful login.

        Args:
            username: Account username.
        """
        with self._lock:
            self._failures.pop(username.casefold(), None)
