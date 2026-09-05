"""Unit tests: fast seed + hot not blocked by deep bootstrap."""
import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from parser.engine.parser_engine import ParserEngine


class ParserEngineSlaTests(unittest.IsolatedAsyncioTestCase):
    async def test_hot_runs_without_awaiting_deep(self):
        """Deep scheduling must be fire-and-forget; hot must still run."""
        session = MagicMock()
        engine = ParserEngine(session)

        seed_done = asyncio.Event()
        hot_called = asyncio.Event()
        deep_schedule_calls = []

        async def fake_seeds(tasks):
            seed_done.set()
            return 0

        def fake_schedule():
            deep_schedule_calls.append(True)

        async def fake_hot(tasks):
            hot_called.set()
            return 0

        engine.bootstrap_engine.run_pending_seeds = fake_seeds
        engine.bootstrap_engine.schedule_deep_from_queue = fake_schedule
        engine.hot_engine.run = fake_hot

        mock_task = MagicMock()
        mock_task.bootstrap_done = True
        mock_task.is_active = True

        with patch(
            "parser.engine.parser_engine.ParserQueues.drain_wake",
            new=AsyncMock(return_value=[]),
        ), patch.object(
            engine.task_loader,
            "load_tasks",
            new=AsyncMock(return_value=[mock_task]),
        ), patch.object(
            engine.task_loader,
            "force_reload",
            new=AsyncMock(return_value=[mock_task]),
        ), patch(
            "parser.engine.parser_engine.config"
        ) as cfg:
            cfg.PARSER_TEST_MODE = True
            cfg.HOT_CYCLE_TARGET_SECONDS = 2.0
            cfg.PARSER_TEST_MAX_TASKS = 10
            await engine.run_cycle()

        self.assertTrue(seed_done.is_set())
        self.assertTrue(hot_called.is_set())
        # schedule called at least once (start + after seed)
        self.assertGreaterEqual(len(deep_schedule_calls), 1)

    async def test_seed_uses_page1_fast(self):
        from parser.engine.bootstrap_engine import BootstrapEngine

        session = MagicMock()
        engine = BootstrapEngine(session)
        task = MagicMock()
        task.id = 42
        task.query = "iphone"

        products = [MagicMock()]
        events = [{"notify_mode": "bootstrap"}]

        with patch(
            "parser.engine.bootstrap_engine.wb_api.search",
            new=AsyncMock(return_value=products),
        ) as search_mock, patch.object(
            engine.processor,
            "process_fast_seed",
            new=AsyncMock(return_value=len(events)),
        ) as process_mock, patch(
            "parser.engine.bootstrap_engine.RedisStreams.add_bootstrap_event",
            new=AsyncMock(),
        ), patch(
            "parser.engine.bootstrap_engine.ParserQueues.enqueue_deep",
            new=AsyncMock(),
        ) as deep_mock, patch(
            "parser.engine.bootstrap_engine.config"
        ) as cfg:
            cfg.BOOTSTRAP_DEEP_ENABLED = True
            cfg.BOOTSTRAP_MAX_PAGES = 10
            cfg.PARSER_TEST_MODE = False
            count = await engine.run_seed(task)

        search_mock.assert_awaited_once_with("iphone", page=1, fast=True)
        process_mock.assert_awaited_once()
        deep_mock.assert_awaited_once_with(42)
        self.assertEqual(count, 1)

    async def test_production_seed_is_not_awaited_before_hot(self):
        session = MagicMock()
        engine = ParserEngine(session)

        pending = MagicMock()
        pending.bootstrap_done = False
        pending.is_active = True
        pending.id = 99

        active = MagicMock()
        active.bootstrap_done = True
        active.is_active = True
        active.id = 1

        engine.bootstrap_engine.schedule_deep_from_queue = MagicMock()
        engine.bootstrap_engine.schedule_pending_seeds = MagicMock(return_value=1)
        engine.hot_engine.run = AsyncMock(return_value=0)

        with patch(
            "parser.engine.parser_engine.ParserQueues.drain_wake",
            new=AsyncMock(return_value=[]),
        ), patch.object(
            engine.task_loader,
            "load_tasks",
            new=AsyncMock(return_value=[pending, active]),
        ), patch.object(
            engine.task_loader,
            "force_reload",
            new=AsyncMock(return_value=[pending, active]),
        ), patch(
            "parser.engine.parser_engine.config"
        ) as cfg:
            cfg.PARSER_TEST_MODE = False
            cfg.HOT_CYCLE_TARGET_SECONDS = 0
            await engine.run_cycle()

        engine.bootstrap_engine.schedule_pending_seeds.assert_called_once()
        engine.hot_engine.run.assert_awaited_once_with([active])


class DeepMergeNoSpamTests(unittest.IsolatedAsyncioTestCase):
    async def test_known_ids_not_re_persisted_as_events(self):
        from parser.engine.task_processor import TaskProcessor
        from parser.wb.wb_models import WBProduct

        session = MagicMock()
        session.commit = AsyncMock()
        session.execute = AsyncMock()

        processor = TaskProcessor(session)
        task = MagicMock()
        task.id = 7
        task.user_id = 1
        task.price_min = None
        task.price_max = None

        known = WBProduct(
            id=100,
            name="Known",
            price=1000,
            supplier="S",
            supplier_rating=5.0,
            rating=5.0,
            url="http://x",
            root=100,
            brand="B",
        )
        fresh = WBProduct(
            id=200,
            name="Fresh",
            price=2000,
            supplier="S",
            supplier_rating=5.0,
            rating=5.0,
            url="http://y",
            root=200,
            brand="B",
        )

        with patch(
            "parser.engine.task_processor.TaskSnapshotStore.get_prices",
            new=AsyncMock(return_value={100: 1000}),
        ), patch(
            "parser.engine.task_processor.TaskSnapshotStore.merge_prices",
            new=AsyncMock(),
        ) as merge_mock, patch(
            "parser.engine.task_processor.filter_products_async",
            new=AsyncMock(return_value=[known, fresh]),
        ), patch.object(
            processor,
            "_persist_product",
            new=AsyncMock(return_value=(MagicMock(id=1), 2000)),
        ) as persist_mock, patch.object(
            processor,
            "_mark_task_checked",
            new=AsyncMock(),
        ), patch(
            "parser.engine.task_processor.config"
        ) as cfg:
            cfg.PARSER_TEST_MODE = False
            merged = await processor.process_deep_merge(task, [known, fresh])

        self.assertEqual(merged, 1)
        persist_mock.assert_awaited_once()
        merge_mock.assert_awaited()


if __name__ == "__main__":
    unittest.main()
