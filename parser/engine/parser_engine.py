"""Parser engine - fast seed + hot cycle; deep scan never blocks hot."""
import asyncio
import time

from sqlalchemy.ext.asyncio import AsyncSession

from core.config import config
from core.logger import logger
from infrastructure.redis.parser_queues import ParserQueues
from parser.engine.bootstrap_engine import BootstrapEngine
from parser.engine.hot_engine import HotEngine
from parser.services.task_loader import TaskLoader


class ParserEngine:
    """Orchestrates fast seed, hot page-1 watch, and background deep merge."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.task_loader = TaskLoader(session)
        self.bootstrap_engine = BootstrapEngine(session)
        self.hot_engine = HotEngine(session)

    async def run_cycle(self) -> None:
        """One cycle: wake → seed pending → hot; deep is fire-and-forget."""
        cycle_start = time.monotonic()
        hot_elapsed = 0.0

        try:
            woken = await ParserQueues.drain_wake()
            if woken:
                logger.info("Parser wake: %s task(s) %s", len(woken), woken)
                tasks = await self.task_loader.force_reload()
            else:
                tasks = await self.task_loader.load_tasks()

            # Kick deep workers without awaiting them (must not stall hot).
            self.bootstrap_engine.schedule_deep_from_queue()

            # Never hold existing hot monitoring behind a new category. Seeds
            # publish their first events in background as products are ready.
            if config.PARSER_TEST_MODE:
                await self.bootstrap_engine.run_pending_seeds(tasks)
            else:
                self.bootstrap_engine.schedule_pending_seeds(tasks)

            tasks = await self.task_loader.force_reload()
            hot_tasks = [
                t for t in tasks
                if getattr(t, "bootstrap_done", False) and t.is_active
            ]
            if config.PARSER_TEST_MODE and hot_tasks:
                hot_tasks = hot_tasks[: config.PARSER_TEST_MAX_TASKS]

            hot_start = time.monotonic()
            if hot_tasks:
                await self.hot_engine.run(hot_tasks)
            else:
                logger.debug("No seeded tasks for hot cycle")
            hot_elapsed = time.monotonic() - hot_start

        except Exception as e:
            logger.error("Error in parser cycle: %s", e, exc_info=True)

        # Pace by hot-phase target so seed/deep never redefine the 2s SLA.
        # If seed+hot already exceeded the target, sleep 0.
        elapsed = time.monotonic() - cycle_start
        # Prefer pacing relative to hot when hot ran; fall back to full cycle.
        pace_basis = hot_elapsed if hot_elapsed > 0 else elapsed
        # Still account for seed time in the overall cycle so we don't busy-loop:
        sleep_for = max(0.0, config.HOT_CYCLE_TARGET_SECONDS - elapsed)
        if sleep_for > 0 and not config.PARSER_TEST_MODE:
            await asyncio.sleep(sleep_for)

        logger.debug(
            "Parser cycle finished in %.2fs (hot %.2fs, sleep %.2fs, pace_basis %.2fs)",
            elapsed,
            hot_elapsed,
            sleep_for,
            pace_basis,
        )
