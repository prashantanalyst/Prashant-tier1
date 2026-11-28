import time
from typing import Any


class TTLCache:
    """Tiny in-process TTL cache. Swap for Redis if you run more than one worker."""

    def __init__(self, ttl: int = 3600, max_items: int = 2000):
        self.ttl, self.max_items = ttl, max_items
        self._d: dict[str, tuple[float, Any]] = {}

    def get(self, key: str):
        hit = self._d.get(key)
        if not hit:
            return None
        if hit[0] < time.time():
            self._d.pop(key, None)
            return None
        return hit[1]

    def set(self, key: str, value: Any) -> None:
        if len(self._d) >= self.max_items:
            self._d.pop(next(iter(self._d)))
        self._d[key] = (time.time() + self.ttl, value)
