"""In-memory sliding-window rate limiter for OIDC ingest endpoints."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable
from math import ceil


class SlidingWindowLimiter:
    """Sliding-window counter returning allow decision and Retry-After seconds."""

    def __init__(
        self,
        *,
        limit: int,
        window_seconds: float,
        monotonic: Callable[[], float],
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._monotonic = monotonic
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> tuple[bool, int]:
        """Consume one slot for key when under the limit.

        Args:
            key: Rate-limit bucket identifier (client IP or repository_id).

        Returns:
            Tuple `(allowed, retry_after_seconds)`.
        """
        now = self._monotonic()
        cutoff = now - self._window
        bucket = self._buckets[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self._limit:
            wait = max(1, ceil(self._window - (now - bucket[0])))
            return False, wait
        bucket.append(now)
        return True, 0
