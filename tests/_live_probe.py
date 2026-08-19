"""Live probe: run real WB search + hybrid filter, print diagnostics.

Run from server:
    cd /home/wb/apps/WBParser
    PYTHONPATH=. PROXY_LIST= sudo -u wb .venv/bin/python3 tests/_live_probe.py "iPhone 17 512 ГБ" 500 150000
"""
import asyncio
import sys
from dataclasses import dataclass
from typing import List, Optional

from core.config import config
from parser.processing.filters import (
    _ai_relevance_scores,
    _decide_relevance,
    filter_products_async,
)
from parser.wb.wb_api import wb_api


@dataclass
class ExcludeWord:
    word: str


@dataclass
class Task:
    query: str
    price_min: Optional[int]
    price_max: Optional[int]
    exclude_words: List[ExcludeWord]


async def main():
    query = sys.argv[1] if len(sys.argv) > 1 else "iPhone 17 512 ГБ"
    pmin = int(sys.argv[2]) if len(sys.argv) > 2 else 500
    pmax = int(sys.argv[3]) if len(sys.argv) > 3 else 150_000

    task = Task(query=query, price_min=pmin, price_max=pmax, exclude_words=[])

    print(f"=== query='{query}' range={pmin}-{pmax} ===")
    products = await wb_api.search_all_pages(task.query, max_pages=1)
    print(f"WB returned: {len(products)} products (first page)")
    with_price = sum(1 for p in products if p.price is not None)
    print(f"With price: {with_price}   without: {len(products) - with_price}")

    names = [p.name for p in products]
    scores = _ai_relevance_scores(task.query, names) if config.RELEVANCE_AI_ENABLED else None

    if scores is not None:
        above_old = sum(1 for s in scores if s >= 0.72)
        above_new = sum(1 for s in scores if s >= config.RELEVANCE_AI_THRESHOLD)
        print(
            f"AI score histogram: >=0.72 (old thr): {above_old}   "
            f"  >=0.60 (new thr): {above_new}  min={min(scores):.3f} max={max(scores):.3f}"
        )

    # Dump what hybrid decides product-by-product for the first 15 items
    print("\nHybrid decision (first 15):")
    for i, p in enumerate(products[:15]):
        ai_score = scores[i] if scores else None
        passes, reason = _decide_relevance(p.name, task.query, ai_score)
        mark = "✓" if passes else "✗"
        short_name = (p.name or "")[:55]
        print(f"  {mark} id={p.id:>10} price={p.price}  {short_name}  [{reason}]")

    filtered = await filter_products_async(products, task)
    print(f"\nFinal filtered count: {len(filtered)}")
    for p in filtered[:12]:
        print(f"  KEEP id={p.id:>10} price={p.price}  {(p.name or '')[:70]}")


if __name__ == "__main__":
    asyncio.run(main())
