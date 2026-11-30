import time
from collections import defaultdict, deque

from backend.app.core.errors import APIError


class RateLimiter:
    """Sliding-window limit that protects paid provider quota in a single process."""

    def __init__(self, limit: int, window_seconds: float = 60):
        """Configure how many calls each client may make within the window."""
        self.limit = limit
        self.window = window_seconds
        self._calls: dict[str, deque[float]] = defaultdict(deque)

    def check(self, client: str) -> None:
        """Record one call or raise 429 when the client has used its allowance."""
        now = time.monotonic()
        if len(self._calls) > 10_000:
            self._calls = defaultdict(
                deque,
                {
                    key: calls
                    for key, calls in self._calls.items()
                    if calls and calls[-1] > now - self.window
                },
            )
        calls = self._calls[client]
        while calls and calls[0] <= now - self.window:
            calls.popleft()
        if len(calls) >= self.limit:
            raise APIError(429, "Too many requests. Please wait a minute.", "rate_limited")
        calls.append(now)
