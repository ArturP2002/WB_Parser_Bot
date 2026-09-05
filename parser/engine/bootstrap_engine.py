"""Bootstrap parser: fast page-1 seed + optional background deep merge."""
import asyncio
from typing import List

import database.db as _db_module
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import config
from core.logger import logger
from database.models.search_task import SearchTask
from database.repositories.task_repository import SearchTaskRepository
from infrastructure.redis.parser_queues import ParserQueues
from infrastructure.redis.redis_streams import RedisStreams
from parser.engine.task_processor import TaskProcessor
from parser.wb.wb_api import wb_api


class BootstrapEngine:
    """Fast seed (page 1) for hot-ready; deep pages run in background."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.processor = TaskProcessor(session)
        self._seed_sem = asyncio.Semaphore(config.SEED_MAX_CONCURRENT)
        self._seed_running: set[asyncio.Task] = set()
        self._seed_in_flight: set[int] = set()
        self._deep_sem = asyncio.Semaphore(config.BOOTSTRAP_MAX_CONCURRENT)
        self._deep_running: set[asyncio.Task] = set()
        self._deep_in_flight: set[int] = set()

    async def run_seed(self, task: SearchTask) -> int:
        """Page-1 fast fetch → bootstrap notifications → mark hot-ready."""
        logger.info(f"Seed task {task.id}: query='{task.query}' (page 1, fast)")
        wb_products = await wb_api.search(task.query, page=1, fast=True)
        event_count = await self.processor.process_fast_seed(
            task,
            wb_products,
            RedisStreams.add_bootstrap_event,
        )

        if (
            config.BOOTSTRAP_DEEP_ENABLED
            and config.BOOTSTRAP_MAX_PAGES > 1
            and not config.PARSER_TEST_MODE
        ):
            await ParserQueues.enqueue_deep(task.id)

        return event_count

    def schedule_pending_seeds(self, tasks: List[SearchTask]) -> int:
        """Start pending seeds in background so active hot tasks never wait."""
        if config.PARSER_TEST_MODE:
            return 0

        scheduled = 0
        for task in tasks:
            if task.bootstrap_done or task.id in self._seed_in_flight:
                continue
            self._seed_in_flight.add(task.id)
            background = asyncio.create_task(self._seed_worker(task.id))
            self._seed_running.add(background)
            background.add_done_callback(self._seed_running.discard)
            scheduled += 1

        if scheduled:
            logger.info(f"Scheduled {scheduled} fast seed task(s) in background")
        return scheduled

    async def _seed_worker(self, task_id: int) -> None:
        try:
            async with self._seed_sem:
                factory = _db_module.AsyncSessionLocal
                async with factory() as session:
                    repo = SearchTaskRepository(session)
                    task = await repo.get_by_id(task_id)
                    if not task or not task.is_active or task.bootstrap_done:
                        return
                    engine = BootstrapEngine(session)
                    await engine.run_seed(task)
        except Exception as e:
            logger.error(f"Seed failed for task {task_id}: {e}", exc_info=True)
        finally:
            self._seed_in_flight.discard(task_id)

    async def run_pending_seeds(self, tasks: List[SearchTask]) -> int:
        """Await pending seeds (test/backwards-compatible path)."""
        pending = [t for t in tasks if not t.bootstrap_done]
        if not pending:
            return 0

        limit = 1 if config.PARSER_TEST_MODE else config.SEED_MAX_CONCURRENT
        batch = pending[:limit]
        logger.info(f"Seeding {len(batch)} pending task(s) (of {len(pending)})")

        results = await asyncio.gather(
            *[self._seed_safe(task) for task in batch],
            return_exceptions=True,
        )
        total = 0
        for task, result in zip(batch, results):
            if isinstance(result, Exception):
                logger.error(
                    f"Seed failed for task {task.id}: {result}",
                    exc_info=result,
                )
            else:
                total += int(result or 0)
        return total

    async def _seed_safe(self, task: SearchTask) -> int:
        # Each seed uses its own DB session when run concurrently.
        factory = _db_module.AsyncSessionLocal
        async with factory() as session:
            engine = BootstrapEngine(session)
            return await engine.run_seed(task)

    async def run_deep(self, task: SearchTask) -> int:
        """Fetch pages 2..N and merge into snapshot/DB without re-spamming."""
        if config.BOOTSTRAP_MAX_PAGES <= 1:
            return 0
        logger.info(
            f"Deep task {task.id}: query='{task.query}' "
            f"(pages 2..{config.BOOTSTRAP_MAX_PAGES})"
        )
        wb_products = await wb_api.search_all_pages(
            task.query,
            max_pages=config.BOOTSTRAP_MAX_PAGES,
            fast=False,
            start_page=2,
        )
        return await self.processor.process_deep_merge(task, wb_products)

    def schedule_deep_from_queue(self) -> None:
        """Drain deep queue into background tasks (non-blocking for hot cycle)."""
        if not config.BOOTSTRAP_DEEP_ENABLED or config.PARSER_TEST_MODE:
            return
        if config.BOOTSTRAP_MAX_PAGES <= 1:
            return

        async def _pump() -> None:
            # Non-blocking drain of currently queued ids; each runs under semaphore.
            while True:
                task_id = await ParserQueues.pop_deep(timeout=0)
                if task_id is None:
                    break
                if task_id in self._deep_in_flight:
                    continue
                self._deep_in_flight.add(task_id)
                bg = asyncio.create_task(self._deep_worker(task_id))
                self._deep_running.add(bg)
                bg.add_done_callback(self._deep_running.discard)

        # Schedule pump without awaiting deep work itself.
        pump = asyncio.create_task(_pump())
        self._deep_running.add(pump)
        pump.add_done_callback(self._deep_running.discard)

    async def _deep_worker(self, task_id: int) -> None:
        try:
            async with self._deep_sem:
                factory = _db_module.AsyncSessionLocal
                async with factory() as session:
                    repo = SearchTaskRepository(session)
                    task = await repo.get_by_id(task_id)
                    if not task or not task.is_active:
                        logger.info(f"Deep skip task {task_id}: missing or inactive")
                        return
                    engine = BootstrapEngine(session)
                    await engine.run_deep(task)
        except Exception as e:
            logger.error(f"Deep failed for task {task_id}: {e}", exc_info=True)
        finally:
            self._deep_in_flight.discard(task_id)

    # --- backwards-compatible aliases (tests / old call sites) ---

    async def run_task(self, task: SearchTask) -> int:
        return await self.run_seed(task)

    async def run_pending(self, tasks: List[SearchTask]) -> int:
        return await self.run_pending_seeds(tasks)
