"""Per-proxy rate limiter for parallel hot fetch."""
import asyncio
import time
from typing import Dict

from infrastructure.http.proxy_pool import Proxy


class ProxyRateLimiter:
    """Token-bucket limiter keyed by proxy URL."""

    def __init__(self, requests_per_second: float):
        self._interval = 1.0 / requests_per_second if requests_per_second > 0 else 0.0
        self._last_request: Dict[str, float] = {}
        self._lock = asyncio.Lock()

    async def acquire(self, proxy: Proxy | None) -> None:
        if self._interval <= 0 or proxy is None:
            return

        key = proxy.url
        async with self._lock:
            now = time.monotonic()
            last = self._last_request.get(key, 0.0)
            wait = self._interval - (now - last)
            if wait > 0:
                await asyncio.sleep(wait)
                now = time.monotonic()
            self._last_request[key] = now
