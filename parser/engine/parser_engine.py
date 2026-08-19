"""Parser engine - bootstrap + hot cycle orchestration."""
import asyncio
import time
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from parser.services.task_loader import TaskLoader
from parser.engine.bootstrap_engine import BootstrapEngine
from parser.engine.hot_engine import HotEngine
from core.logger import logger
from core.config import config


class ParserEngine:
    """Orchestrates bootstrap (deep scan) and hot (page-1) cycles."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.task_loader = TaskLoader(session)
        self.bootstrap_engine = BootstrapEngine(session)
        self.hot_engine = HotEngine(session)

    async def run_cycle(self) -> None:
        """Run one parser cycle: bootstrap pending tasks, then hot fetch."""
        cycle_start = time.monotonic()

        try:
            tasks = await self.task_loader.load_tasks()
            await self.bootstrap_engine.run_pending(tasks)

            tasks = await self.task_loader.force_reload()
            hot_tasks = [
                t for t in tasks
                if getattr(t, "bootstrap_done", False) and t.is_active
            ]
            if config.PARSER_TEST_MODE and hot_tasks:
                hot_tasks = hot_tasks[: config.PARSER_TEST_MAX_TASKS]

            if hot_tasks:
                await self.hot_engine.run(hot_tasks)
            else:
                logger.debug("No bootstrapped tasks for hot cycle")

        except Exception as e:
            logger.error("Error in parser cycle: %s", e, exc_info=True)

        elapsed = time.monotonic() - cycle_start
        sleep_for = max(0.0, config.HOT_CYCLE_TARGET_SECONDS - elapsed)
        if sleep_for > 0 and not config.PARSER_TEST_MODE:
            await asyncio.sleep(sleep_for)

        logger.debug("Parser cycle finished in %.2fs (sleep %.2fs)", elapsed, sleep_for)
