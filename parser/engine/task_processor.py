"""Shared task processing: product upsert and event emission."""
import asyncio
from datetime import datetime
from typing import Awaitable, Callable, Dict, List, Optional, Set

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import config
from core.logger import logger
from database.models.search_task import SearchTask
from database.repositories.product_repository import ProductRepository
from database.repositories.task_repository import SearchTaskRepository
from event_detector.detector.price_detector import PriceDetector
from parser.processing.deduplicator import Deduplicator
from parser.processing.filters import (
    filter_products_async,
    filter_products_light,
    filter_products_seed_fast,
)
from parser.processing.product_normalizer import ProductNormalizer
from parser.processing.seller_grouper import SellerGrouper
from parser.snapshot.task_snapshot import TaskSnapshotStore
from parser.wb.wb_models import WBProduct


class TaskProcessor:
    """Persists products and builds notification events."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.normalizer = ProductNormalizer()
        self.deduplicator = Deduplicator(session)
        self.seller_grouper = SellerGrouper(session)
        self.product_repo = ProductRepository(session)
        self.task_repo = SearchTaskRepository(session)
        self.price_detector = PriceDetector(session)

    async def _persist_product(
        self,
        wb_product: WBProduct,
        task: SearchTask,
    ):
        existing_product, is_new = await self.deduplicator.deduplicate(
            wb_product,
            task.user_id,
        )
        if is_new:
            normalized_name = await asyncio.to_thread(
                self.normalizer.normalize,
                wb_product.name,
            )
            product = await self.product_repo.create_or_update(
                wb_id=wb_product.id,
                user_id=task.user_id,
                name=wb_product.name,
                root_id=wb_product.root,
                normalized_name=normalized_name,
                brand=wb_product.brand,
                seller=wb_product.supplier,
                rating=wb_product.rating,
                url=wb_product.url,
            )
        else:
            product = existing_product
            if product is None:
                return None

        if wb_product.supplier:
            await self.seller_grouper.seller_repo.create_or_update(
                product_id=product.id,
                seller_name=wb_product.supplier,
                price=wb_product.price,
                rating=wb_product.supplier_rating,
            )

        best_price = await self.seller_grouper.get_best_price(product.id)
        if best_price is None:
            best_price = wb_product.price
        return product, best_price

    async def process_bootstrap(self, task: SearchTask, wb_products: List[WBProduct]) -> List[dict]:
        filtered = await filter_products_async(wb_products, task)
        if config.PARSER_TEST_MODE:
            filtered = filtered[: config.PARSER_TEST_MAX_PRODUCTS]

        events: List[dict] = []
        snapshot: Dict[int, int] = {}

        for wb_product in filtered:
            if wb_product.price is None:
                continue
            persisted = await self._persist_product(wb_product, task)
            if not persisted:
                continue
            product, best_price = persisted
            if best_price is None:
                continue

            snapshot[wb_product.id] = best_price
            event = await self.price_detector.detect_event(
                product=product,
                task=task,
                current_price=best_price,
            )
            if event:
                event["notify_mode"] = "bootstrap"
                events.append(event)

        await TaskSnapshotStore.save_prices(task.id, snapshot)
        await self._mark_task_checked(task.id, bootstrap_done=True)
        await self.session.commit()

        logger.info(
            "Bootstrap task %s: %s products → %s events",
            task.id,
            len(filtered),
            len(events),
        )
        return events

    async def process_fast_seed(
        self,
        task: SearchTask,
        wb_products: List[WBProduct],
        emit_event: Callable[[dict], Awaitable[None]],
    ) -> int:
        """Build page-1 baseline and stream initial events immediately.

        This intentionally avoids the AI pipeline. It persists one matching
        product at a time and publishes its event as soon as the database
        transaction is visible to the notifier, instead of waiting for the
        whole WB page to finish.
        """
        filtered = filter_products_seed_fast(wb_products, task)
        snapshot = {
            product.id: product.price
            for product in filtered
            if product.price is not None
        }

        emitted = 0
        max_events = max(1, config.SEED_NOTIFICATION_MAX_PRODUCTS)
        for wb_product in filtered:
            if emitted >= max_events:
                break
            if wb_product.price is None:
                continue

            persisted = await self._persist_product(wb_product, task)
            if not persisted:
                continue
            product, best_price = persisted
            if best_price is None:
                continue

            event = await self.price_detector.detect_event(
                product=product,
                task=task,
                current_price=best_price,
            )
            if not event:
                continue

            event["notify_mode"] = "bootstrap"
            # Product/seller and price history must be visible before notifier
            # reads the event from Redis.
            await self.session.commit()
            await emit_event(event)
            emitted += 1

        # Keep the whole fast-filtered page as hot baseline so the next hot
        # cycle does not resend page-1 products that exceeded the chat cap.
        await TaskSnapshotStore.save_prices(task.id, snapshot)
        await self._mark_task_checked(task.id, bootstrap_done=True)
        await self.session.commit()

        logger.info(
            f"Fast seed task {task.id}: {len(filtered)} baseline products, "
            f"{emitted} events streamed"
        )
        return emitted

    async def process_deep_merge(
        self,
        task: SearchTask,
        wb_products: List[WBProduct],
    ) -> int:
        """Persist deeper pages into DB/snapshot without re-notifying known wb_ids."""
        old_snapshot = await TaskSnapshotStore.get_prices(task.id)
        filtered = await filter_products_async(wb_products, task)
        if config.PARSER_TEST_MODE:
            filtered = filtered[: config.PARSER_TEST_MAX_PRODUCTS]

        snapshot_update: Dict[int, int] = {}
        merged = 0
        for wb_product in filtered:
            if wb_product.price is None:
                continue
            if wb_product.id in old_snapshot:
                # Already seeded/notified — only refresh price in snapshot.
                snapshot_update[wb_product.id] = wb_product.price
                continue
            persisted = await self._persist_product(wb_product, task)
            if not persisted:
                continue
            product, best_price = persisted
            if best_price is None:
                continue
            snapshot_update[wb_product.id] = best_price
            merged += 1

        await TaskSnapshotStore.merge_prices(task.id, snapshot_update)
        await self._mark_task_checked(task.id, bootstrap_done=True)
        await self.session.commit()

        logger.info(
            f"Deep merge task {task.id}: {len(filtered)} products scanned, "
            f"{merged} new persisted (no spam)"
        )
        return merged

    async def process_hot(
        self,
        task: SearchTask,
        wb_products: List[WBProduct],
    ) -> List[dict]:
        old_snapshot = await TaskSnapshotStore.get_prices(task.id)
        light_filtered = filter_products_light(wb_products, task)
        current_prices = {
            p.id: p.price
            for p in light_filtered
            if p.price is not None
        }

        new_ids, drop_ids, enter_ids = TaskSnapshotStore.diff(
            old_snapshot,
            current_prices,
            min_price_change=config.MIN_PRICE_CHANGE,
            price_max=task.price_max,
        )

        by_id = {p.id: p for p in light_filtered}
        events: List[dict] = []
        raw_new_ids = set(new_ids)
        ai_pass_ids = set(new_ids)

        if new_ids:
            new_products = [by_id[wb_id] for wb_id in new_ids if wb_id in by_id]
            ai_filtered = await filter_products_async(new_products, task)
            ai_pass_ids = {p.id for p in ai_filtered}

        candidate_ids: Set[int] = set(drop_ids) | set(enter_ids) | ai_pass_ids

        for wb_id in candidate_ids:
            wb_product = by_id.get(wb_id)
            if not wb_product or wb_product.price is None:
                continue
            persisted = await self._persist_product(wb_product, task)
            if not persisted:
                continue
            product, best_price = persisted
            if best_price is None:
                continue

            event = await self.price_detector.detect_event(
                product=product,
                task=task,
                current_price=best_price,
            )
            if event:
                event["notify_mode"] = "watch"
                events.append(event)

        snapshot_update = {
            wb_id: price
            for wb_id, price in current_prices.items()
            if wb_id not in raw_new_ids or wb_id in ai_pass_ids
        }
        await TaskSnapshotStore.merge_prices(task.id, snapshot_update)
        await self._mark_task_checked(task.id, bootstrap_done=True)
        await self.session.commit()
        return events

    async def _mark_task_checked(
        self,
        task_id: int,
        *,
        bootstrap_done: bool,
    ) -> None:
        values = {"last_check": datetime.utcnow()}
        if bootstrap_done:
            values["bootstrap_done"] = True
        await self.session.execute(
            update(SearchTask)
            .where(SearchTask.id == task_id)
            .values(**values)
        )
