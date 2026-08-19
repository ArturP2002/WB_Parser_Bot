"""Bootstrap parser: full depth scan + initial chat spam."""
from typing import List

from sqlalchemy.ext.asyncio import AsyncSession

from core.config import config
from core.logger import logger
from database.models.search_task import SearchTask
from infrastructure.redis.redis_streams import RedisStreams
from parser.engine.task_processor import TaskProcessor
from parser.wb.wb_api import wb_api


class BootstrapEngine:
    """Runs one-time deep scan when a category is added."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.processor = TaskProcessor(session)

    async def run_task(self, task: SearchTask) -> int:
        logger.info(
            "Bootstrap task %s: query='%s' (up to %s pages)",
            task.id,
            task.query,
            config.BOOTSTRAP_MAX_PAGES,
        )
        wb_products = await wb_api.search_all_pages(
            task.query,
            max_pages=config.BOOTSTRAP_MAX_PAGES,
            fast=False,
        )
        events = await self.processor.process_bootstrap(task, wb_products)
        for event in events:
            await RedisStreams.add_bootstrap_event(event)
        return len(events)

    async def run_pending(self, tasks: List[SearchTask]) -> int:
        pending = [t for t in tasks if not t.bootstrap_done]
        if not pending:
            return 0

        limit = 1 if config.PARSER_TEST_MODE else config.BOOTSTRAP_MAX_CONCURRENT
        total_events = 0
        for task in pending[:limit]:
            try:
                total_events += await self.run_task(task)
            except Exception as e:
                logger.error(
                    "Bootstrap failed for task %s: %s",
                    task.id,
                    e,
                    exc_info=True,
                )
        return total_events
