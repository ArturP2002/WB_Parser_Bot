"""Detector should emit DROP-side events only, never on rises.

Real production incident: client's task for RTX 5070 (range 500-60000 ₽) was
firing dozens of "цена выросла на ~200₽" notifications per parser cycle.
Per Артур's TZ (chat 2026-03-27): only NEW products and PRICE DROPS get
notified — rises are noise.
"""
import unittest
from unittest.mock import AsyncMock, patch

from event_detector.detector.price_detector import PriceDetector


class _FakeProduct:
    def __init__(self, pid: int, name: str = "Видеокарта RTX 5070 Test"):
        self.id = pid
        self.name = name
        self.seller = "TestSeller"
        self.url = "https://example.test/123"


class _FakeTask:
    def __init__(self, tid: int, user_id: int, pmin: int, pmax: int):
        self.id = tid
        self.user_id = user_id
        self.price_min = pmin
        self.price_max = pmax


class TestDropsOnly(unittest.IsolatedAsyncioTestCase):
    def _detector(self, last_price):
        det = PriceDetector(session=None)  # session not used along these paths

        async def _get_last(task_id, product_id):
            return last_price
        async def _set_price(task_id, product_id, price):
            return None

        det.price_cache.get_last_price = _get_last  # type: ignore[assignment]
        det.price_cache.update_price = _set_price  # type: ignore[assignment]
        return det

    async def test_price_rise_emits_no_event(self):
        det = self._detector(last_price=55_730)
        with patch(
            "event_detector.detector.price_detector.EventDeduplication.check_exists",
            new=AsyncMock(return_value=False),
        ), patch(
            "event_detector.detector.price_detector.EventDeduplication.mark_processed",
            new=AsyncMock(return_value=None),
        ):
            event = await det.detect_event(
                product=_FakeProduct(149),
                task=_FakeTask(4, user_id=2, pmin=500, pmax=60_000),
                current_price=55_939,  # +209 — within MIN_PRICE_CHANGE threshold
            )
        self.assertIsNone(event, "rise must not emit event")

    async def test_price_drop_within_range_emits_price_drop(self):
        det = self._detector(last_price=58_879)
        with patch(
            "event_detector.detector.price_detector.EventDeduplication.check_exists",
            new=AsyncMock(return_value=False),
        ), patch(
            "event_detector.detector.price_detector.EventDeduplication.mark_processed",
            new=AsyncMock(return_value=None),
        ):
            event = await det.detect_event(
                product=_FakeProduct(124),
                task=_FakeTask(4, user_id=2, pmin=500, pmax=60_000),
                current_price=58_650,  # -229
            )
        self.assertIsNotNone(event)
        self.assertEqual(event["event_type"], "price_drop")
        self.assertEqual(event["price_old"], 58_879)
        self.assertEqual(event["price_new"], 58_650)

    async def test_drop_below_min_change_threshold_skipped(self):
        det = self._detector(last_price=58_879)
        with patch(
            "event_detector.detector.price_detector.EventDeduplication.check_exists",
            new=AsyncMock(return_value=False),
        ), patch(
            "event_detector.detector.price_detector.EventDeduplication.mark_processed",
            new=AsyncMock(return_value=None),
        ):
            event = await det.detect_event(
                product=_FakeProduct(124),
                task=_FakeTask(4, user_id=2, pmin=500, pmax=60_000),
                current_price=58_780,  # -99 — below MIN_PRICE_CHANGE (200)
            )
        self.assertIsNone(event, "tiny drop must not emit")

    async def test_enter_range_still_works(self):
        # last was above max → drops into range → enter_range
        det = self._detector(last_price=70_000)
        with patch(
            "event_detector.detector.price_detector.EventDeduplication.check_exists",
            new=AsyncMock(return_value=False),
        ), patch(
            "event_detector.detector.price_detector.EventDeduplication.mark_processed",
            new=AsyncMock(return_value=None),
        ):
            event = await det.detect_event(
                product=_FakeProduct(124),
                task=_FakeTask(4, user_id=2, pmin=500, pmax=60_000),
                current_price=58_000,
            )
        self.assertIsNotNone(event)
        self.assertEqual(event["event_type"], "enter_range")

    async def test_new_product_in_range_fires(self):
        det = self._detector(last_price=None)
        with patch(
            "event_detector.detector.price_detector.EventDeduplication.check_exists",
            new=AsyncMock(return_value=False),
        ), patch(
            "event_detector.detector.price_detector.EventDeduplication.mark_processed",
            new=AsyncMock(return_value=None),
        ):
            event = await det.detect_event(
                product=_FakeProduct(999),
                task=_FakeTask(4, user_id=2, pmin=500, pmax=60_000),
                current_price=55_000,
            )
        self.assertIsNotNone(event)
        self.assertEqual(event["event_type"], "new_product")


if __name__ == "__main__":
    unittest.main()
