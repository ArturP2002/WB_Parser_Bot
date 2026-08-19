"""Redis streams for event queue.

Like ``RedisClient``, all calls obtain the underlying redis.Redis via the
per-event-loop factory so that parser and notifier (which run in different
asyncio loops) don't share a connection that was created in another loop.
"""
import json
from typing import Any, Dict, List, Optional, Tuple

from core.logger import logger
from infrastructure.redis.redis_client import redis_client


class RedisStreams:
    """Redis streams for event queue."""

    STREAM_WATCH = "notification_watch"
    STREAM_BOOTSTRAP = "notification_bootstrap"
    # Legacy stream kept for backward compatibility during rollout.
    STREAM_LEGACY = "notification_queue"
    CONSUMER_GROUP = "notification_group"
    CONSUMER_NAME = "notifier_worker"

    @staticmethod
    async def _client():
        """Get the redis.Redis for the current event loop."""
        return await redis_client._get()

    @staticmethod
    async def _ensure_consumer_group(stream: str) -> None:
        client = await RedisStreams._client()
        try:
            await client.xgroup_create(
                name=stream,
                groupname=RedisStreams.CONSUMER_GROUP,
                id="0",
                mkstream=True,
            )
            logger.info(
                "Created consumer group '%s' for stream '%s'",
                RedisStreams.CONSUMER_GROUP,
                stream,
            )
        except Exception as e:
            if "BUSYGROUP" not in str(e) and "already exists" not in str(e).lower():
                logger.warning("Error creating consumer group: %s", e)

    @staticmethod
    async def ensure_consumer_group() -> None:
        await RedisStreams._ensure_consumer_group(RedisStreams.STREAM_WATCH)
        await RedisStreams._ensure_consumer_group(RedisStreams.STREAM_BOOTSTRAP)
        await RedisStreams._ensure_consumer_group(RedisStreams.STREAM_LEGACY)

    @staticmethod
    async def _add(stream: str, event: Dict[str, Any]) -> str:
        client = await RedisStreams._client()
        return await client.xadd(stream, {"data": json.dumps(event)})

    @staticmethod
    async def add_watch_event(event: Dict[str, Any]) -> str:
        return await RedisStreams._add(RedisStreams.STREAM_WATCH, event)

    @staticmethod
    async def add_bootstrap_event(event: Dict[str, Any]) -> str:
        return await RedisStreams._add(RedisStreams.STREAM_BOOTSTRAP, event)

    @staticmethod
    async def add_event(event: Dict[str, Any]) -> str:
        """Legacy helper — routes to watch stream."""
        return await RedisStreams.add_watch_event(event)

    @staticmethod
    async def read_events(
        stream: str,
        count: int = 10,
        block: Optional[int] = None,
    ) -> List[Tuple[str, Dict[str, Any]]]:
        client = await RedisStreams._client()
        await RedisStreams._ensure_consumer_group(stream)
        try:
            messages = await client.xreadgroup(
                groupname=RedisStreams.CONSUMER_GROUP,
                consumername=RedisStreams.CONSUMER_NAME,
                streams={stream: ">"},
                count=count,
                block=block,
            )
        except Exception as e:
            if "NOGROUP" in str(e):
                await RedisStreams._ensure_consumer_group(stream)
                messages = await client.xreadgroup(
                    groupname=RedisStreams.CONSUMER_GROUP,
                    consumername=RedisStreams.CONSUMER_NAME,
                    streams={stream: ">"},
                    count=count,
                    block=block,
                )
            else:
                raise

        events: List[Tuple[str, Dict[str, Any]]] = []
        for _stream_name, stream_messages in messages:
            for message_id, message_data in stream_messages:
                events.append((message_id, json.loads(message_data.get("data", "{}"))))
        return events

    @staticmethod
    async def read_bootstrap_events(
        count: int = 20,
        block: Optional[int] = None,
    ) -> List[Tuple[str, Dict[str, Any]]]:
        return await RedisStreams.read_events(
            RedisStreams.STREAM_BOOTSTRAP,
            count=count,
            block=block,
        )

    @staticmethod
    async def read_watch_events(
        count: int = 10,
        block: Optional[int] = None,
    ) -> List[Tuple[str, Dict[str, Any]]]:
        return await RedisStreams.read_events(
            RedisStreams.STREAM_WATCH,
            count=count,
            block=block,
        )

    @staticmethod
    async def acknowledge_event(stream: str, message_id: str) -> None:
        client = await RedisStreams._client()
        await client.xack(stream, RedisStreams.CONSUMER_GROUP, message_id)
