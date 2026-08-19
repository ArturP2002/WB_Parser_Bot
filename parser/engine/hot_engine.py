"""Hot parser: parallel page-1 fetch for all bootstrapped categories."""
import asyncio
import time
from typing import List, Tuple

import database.db as _db_module
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import config
from core.logger import logger
from database.models.search_task import SearchTask
from infrastructure.redis.redis_streams import RedisStreams
from parser.engine.task_processor import TaskProcessor
from parser.engine.worker_pool import WorkerPool
from parser.wb.wb_api import wb_api
from parser.wb.wb_models import WBProduct


class HotEngine:
    """Fetches page 1 for many tasks in parallel, then diffs snapshots."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.fetch_pool = WorkerPool(max_workers=config.HOT_FETCH_CONCURRENCY)
        self.process_pool = WorkerPool(max_workers=config.HOT_PROCESS_CONCURRENCY)

    async def _fetch_page1(self, task: SearchTask) -> Tuple[SearchTask, List[WBProduct], Exception | None]:
        try:
            products = await wb_api.search(task.query, page=1, fast=True)
            return task, products, None
        except Exception as e:
            return task, [], e

    async def _process_fetch(
        self,
        task: SearchTask,
        products: List[WBProduct],
    ) -> List[dict]:
        factory = _db_module.AsyncSessionLocal
        async with factory() as session:
            processor = TaskProcessor(session)
            try:
                return await processor.process_hot(task, products)
            except Exception as e:
                logger.error("Hot process failed for task %s: %s", task.id, e, exc_info=True)
                await session.rollback()
                return []

    async def run(self, tasks: List[SearchTask]) -> int:
        if not tasks:
            return 0

        if config.PARSER_TEST_MODE and len(tasks) > config.PARSER_TEST_MAX_TASKS:
            tasks = tasks[: config.PARSER_TEST_MAX_TASKS]

        started = time.monotonic()
        logger.info("Hot fetch: %s tasks (target ≤%.1fs)", len(tasks), config.HOT_CYCLE_TARGET_SECONDS)

        fetch_results = await self.fetch_pool.execute(tasks, self._fetch_page1)
        fetch_elapsed = time.monotonic() - started
        logger.info(
            "Hot fetch HTTP phase: %s tasks in %.2fs",
            len(fetch_results),
            fetch_elapsed,
        )

        process_jobs = []
        errors = 0
        for task, products, error in fetch_results:
            if error:
                errors += 1
                logger.warning("Hot fetch error task %s: %s", task.id, error)
                continue
            process_jobs.append((task, products))

        async def _process_wrapper(job: Tuple[SearchTask, List[WBProduct]]):
            task, products = job
            return await self._process_fetch(task, products)

        process_results = await self.process_pool.execute(process_jobs, _process_wrapper)

        total_events = 0
        for events in process_results:
            if not events:
                continue
            total_events += len(events)
            for event in events:
                await RedisStreams.add_watch_event(event)

        total_elapsed = time.monotonic() - started
        logger.info(
            "Hot cycle done: %s tasks, %s errors, %s events in %.2fs",
            len(tasks),
            errors,
            total_events,
            total_elapsed,
        )
        return total_events
