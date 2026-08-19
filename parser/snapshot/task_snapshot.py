"""Redis snapshot storage for hot-cycle diff."""
import json
from typing import Dict, List, Optional, Set, Tuple

from infrastructure.redis.redis_client import redis_client


class TaskSnapshotStore:
    """Stores per-task wb_id → price snapshots in Redis."""

    @staticmethod
    def _key(task_id: int) -> str:
        return f"snapshot:task:{task_id}"

    @staticmethod
    async def get_prices(task_id: int) -> Dict[int, int]:
        client = await redis_client._get()
        raw = await client.hgetall(TaskSnapshotStore._key(task_id))
        prices: Dict[int, int] = {}
        for wb_id, price in raw.items():
            try:
                prices[int(wb_id)] = int(price)
            except (TypeError, ValueError):
                continue
        return prices

    @staticmethod
    async def save_prices(task_id: int, prices: Dict[int, int]) -> None:
        if not prices:
            return
        client = await redis_client._get()
        key = TaskSnapshotStore._key(task_id)
        mapping = {str(wb_id): str(price) for wb_id, price in prices.items()}
        pipe = client.pipeline()
        pipe.delete(key)
        pipe.hset(key, mapping=mapping)
        await pipe.execute()

    @staticmethod
    async def merge_prices(task_id: int, prices: Dict[int, int]) -> None:
        if not prices:
            return
        client = await redis_client._get()
        mapping = {str(wb_id): str(price) for wb_id, price in prices.items()}
        await client.hset(TaskSnapshotStore._key(task_id), mapping=mapping)

    @staticmethod
    async def clear(task_id: int) -> None:
        client = await redis_client._get()
        await client.delete(TaskSnapshotStore._key(task_id))

    @staticmethod
    def diff(
        old: Dict[int, int],
        new: Dict[int, int],
        *,
        min_price_change: int,
        price_max: Optional[int],
    ) -> Tuple[Set[int], Set[int], Set[int]]:
        """Return (new_wb_ids, price_drop_wb_ids, enter_range_wb_ids)."""
        new_ids = set(new.keys()) - set(old.keys())
        price_drops: Set[int] = set()
        enter_range: Set[int] = set()

        for wb_id, current_price in new.items():
            old_price = old.get(wb_id)
            if old_price is None:
                continue
            if (
                current_price < old_price
                and abs(old_price - current_price) >= min_price_change
            ):
                price_drops.add(wb_id)
            elif (
                price_max is not None
                and old_price > price_max
                and current_price <= price_max
            ):
                enter_range.add(wb_id)

        return new_ids, price_drops, enter_range

    @staticmethod
    def serialize_products(products) -> str:
        payload = [
            {
                "id": p.id,
                "name": p.name,
                "price": p.price,
                "supplier": p.supplier,
                "supplier_rating": p.supplier_rating,
                "rating": p.rating,
                "url": p.url,
                "root": p.root,
                "brand": p.brand,
            }
            for p in products
        ]
        return json.dumps(payload, ensure_ascii=False)

    @staticmethod
    def deserialize_products(raw: str):
        from parser.wb.wb_models import WBProduct

        data = json.loads(raw)
        return [WBProduct(**item) for item in data]
