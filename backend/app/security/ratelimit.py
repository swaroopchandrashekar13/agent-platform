"""In-process sliding-window rate limiter.

State lives in the API process. With several API replicas each replica enforces its own
limits, so the effective limit is (replicas x limit); put a shared limiter (Redis or the
reverse proxy) in front when scaling out. See docs/SECURITY.md.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, clock=time.monotonic) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._clock = clock

    def hit(self, key: str, limit: int, window_seconds: float = 60.0) -> tuple[bool, int]:
        """Record a hit. Returns (allowed, retry_after_seconds)."""
        now = self._clock()
        q = self._hits[key]
        while q and q[0] <= now - window_seconds:
            q.popleft()
        if len(q) >= limit:
            return False, max(1, math.ceil(q[0] + window_seconds - now))
        q.append(now)
        if len(self._hits) > 50_000:  # bound memory under key-spraying
            self._evict(now, window_seconds)
        return True, 0

    def count(self, key: str, window_seconds: float = 60.0) -> int:
        now = self._clock()
        return sum(1 for t in self._hits.get(key, ()) if t > now - window_seconds)

    def reset(self) -> None:
        self._hits.clear()

    def _evict(self, now: float, window: float) -> None:
        for key in [k for k, q in self._hits.items() if not q or q[-1] <= now - window]:
            del self._hits[key]
