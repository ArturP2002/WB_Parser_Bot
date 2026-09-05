"""Redis queues for parser wake (new tasks) and background deep scans."""
from typing import List, Optional

from core.logger import logger
from infrastructure.redis.redis_client import redis_client


class ParserQueues:
    """LPUSH/RPOP queues shared between bot (wake) and parser thread."""

    WAKE_KEY = "parser:task_wake"
    DEEP_KEY = "parser:deep_pending"

    @staticmethod
    async def _client():
        return await redis_client._get()

    @staticmethod
    async def wake_task(task_id: int) -> None:
        """Notify parser that a new/updated task needs immediate pickup."""
        client = await ParserQueues._client()
        await client.lpush(ParserQueues.WAKE_KEY, str(task_id))
        logger.debug("Parser wake queued for task %s", task_id)

    @staticmethod
    async def drain_wake(limit: int = 100) -> List[int]:
        """Pop up to ``limit`` wake ids (FIFO via RPOP)."""
        client = await ParserQueues._client()
        ids: List[int] = []
        for _ in range(limit):
            raw = await client.rpop(ParserQueues.WAKE_KEY)
            if raw is None:
                break
            try:
                ids.append(int(raw))
            except (TypeError, ValueError):
                logger.warning("Invalid wake task id: %r", raw)
        return ids

    @staticmethod
    async def enqueue_deep(task_id: int) -> None:
        """Queue a task for background deep scan (pages 2..N)."""
        client = await ParserQueues._client()
        await client.lpush(ParserQueues.DEEP_KEY, str(task_id))
        logger.debug("Deep scan queued for task %s", task_id)

    @staticmethod
    async def pop_deep(timeout: float = 0.0) -> Optional[int]:
        """Pop one deep-pending task id.

        ``timeout`` > 0 uses BRPOP; 0 uses non-blocking RPOP.
        """
        client = await ParserQueues._client()
        if timeout and timeout > 0:
            result = await client.brpop(ParserQueues.DEEP_KEY, timeout=timeout)
            if not result:
                return None
            raw = result[1]
        else:
            raw = await client.rpop(ParserQueues.DEEP_KEY)
            if raw is None:
                return None
        try:
            return int(raw)
        except (TypeError, ValueError):
            logger.warning("Invalid deep task id: %r", raw)
            return None
