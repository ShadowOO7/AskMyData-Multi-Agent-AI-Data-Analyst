"""Tiny in-memory sliding-window rate limiter (used by the public demo; stdlib only)."""

import threading
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    def __init__(self, max_events: int, window_s: float, clock=time.monotonic):
        self.max_events, self.window_s, self.clock = max_events, window_s, clock
        self._events = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, q, now):
        while q and now - q[0] >= self.window_s:
            q.popleft()

    def allow(self, key: str = "global") -> bool:
        """Record one event for `key` and return True, or return False (nothing recorded) if over the limit."""
        now = self.clock()
        with self._lock:
            q = self._events[key]
            self._trim(q, now)
            if len(q) >= self.max_events:
                return False
            q.append(now)
            return True

    def retry_after(self, key: str = "global") -> float:
        now = self.clock()
        with self._lock:
            q = self._events[key]
            self._trim(q, now)
            return 0.0 if len(q) < self.max_events else max(0.0, self.window_s - (now - q[0]))
