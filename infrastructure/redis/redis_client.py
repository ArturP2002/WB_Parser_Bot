"""Redis client for basic operations.

Multi-event-loop safe: the parser runs in its own thread with its own
asyncio loop, while the bot + notifier share the main loop. Each
`redis.asyncio` connection binds to the loop that created it — reusing
one across loops raises ``Task ... got Future ... attached to a different loop``.
We therefore cache one underlying redis.Redis per event loop id.
"""
import asyncio
from typing import Any, Dict, Optional

import redis.asyncio as redis

from core.config import config
from core.logger import logger


class RedisClient:
    """Per-event-loop Redis client wrapper."""

    def __init__(self) -> None:
        # loop_id → connected redis.Redis
        self._clients: Dict[int, redis.Redis] = {}
        # Back-compat: some code still checks `._client`. Mirror the current
        # loop's client there when it exists.
        self._client: Optional[redis.Redis] = None

    def _loop_key(self) -> int:
        try:
            return id(asyncio.get_running_loop())
        except RuntimeError:
            # Shouldn't happen in our call sites (everything is awaited), but
            # fall back to a sentinel so things still function sequentially.
            return 0

    async def _get(self) -> redis.Redis:
        key = self._loop_key()
        client = self._clients.get(key)
        if client is None:
            client = await redis.from_url(
                config.REDIS_URL,
                encoding="utf-8",
                decode_responses=True,
                # Default redis-py socket_timeout is 5s; XREADGROUP BLOCK can wait
                # longer when Redis is busy — do not cap read timeout on the client.
                socket_timeout=None,
                socket_connect_timeout=5,
                health_check_interval=30,
                retry_on_timeout=True,
            )
            self._clients[key] = client
            self._client = client  # back-compat mirror
            logger.debug("Redis client connected for loop_id=%s", key)
        return client

    async def connect(self) -> None:
        """Ensure a connection exists for the current event loop."""
        await self._get()

    async def disconnect(self) -> None:
        """Close the connection associated with the current loop only."""
        key = self._loop_key()
        client = self._clients.pop(key, None)
        if client is not None:
            try:
                await client.close()
            except Exception as e:
                logger.warning("Error closing Redis client for loop %s: %s", key, e)
        if self._client is client:
            self._client = next(iter(self._clients.values()), None)

    async def get(self, key: str) -> Optional[str]:
        client = await self._get()
        return await client.get(key)

    async def set(
        self,
        key: str,
        value: Any,
        ex: Optional[int] = None,
    ) -> bool:
        client = await self._get()
        return await client.set(key, str(value), ex=ex)

    async def delete(self, key: str) -> int:
        client = await self._get()
        return await client.delete(key)

    async def exists(self, key: str) -> bool:
        client = await self._get()
        return await client.exists(key) > 0

    async def incr(self, key: str, amount: int = 1) -> int:
        client = await self._get()
        return await client.incrby(key, amount)

    async def expire(self, key: str, seconds: int) -> bool:
        client = await self._get()
        return await client.expire(key, seconds)


# Global Redis client instance
redis_client = RedisClient()
