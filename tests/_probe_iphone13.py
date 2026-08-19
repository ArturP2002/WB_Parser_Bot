"""Verify the numeric-token gate: iPhone 14 must not match 'iPhone 13' query."""
import asyncio
import sys
from dataclasses import dataclass, field
from typing import List, Optional

from parser.processing.filters import (
    _decide_relevance,
    _missing_query_numerics,
    _query_numeric_tokens,
    filter_products_async,
)
from parser.wb.wb_api import wb_api


@dataclass
class Task:
    query: str
    price_min: Optional[int] = None
    price_max: Optional[int] = None
    exclude_words: List = field(default_factory=list)


async def main():
    query = "iPhone 13 Pro 512 Gb"
    print(f"Query: {query!r}")
    print(f"Numeric tokens extracted: {_query_numeric_tokens(query)}")

    # Unit-level check on the exact strings from the incident
    probe_names = [
        ("Смартфон iPhone 14 Pro 512 ГБ черный восстановленный", False),
        ("iPhone 13 Pro 512 ГБ Graphite", True),
        ("iPhone 13 Pro 256 ГБ Silver",  False),
        ("iPhone 13 Pro Max 512 ГБ",     True),
        ("Смартфон iPhone 13 Pro 512 ГБ, Mint", True),
    ]
    print("\nUnit probes:")
    for name, expected_pass in probe_names:
        passes, reason = _decide_relevance(name, query, ai_score=0.9)
        ok = "OK  " if passes == expected_pass else "FAIL"
        mark = "PASS" if passes else "DROP"
        print(f"  {ok}  {mark}  {name!r}  ← {reason}")
        if passes != expected_pass:
            sys.exit(1)

    # Live probe against real WB search
    print("\nLive WB search + filter pipeline:")
    task = Task(query=query, price_min=500, price_max=65000)
    products = await wb_api.search_all_pages(task.query, max_pages=1)
    print(f"  WB returned {len(products)} products (page 1)")

    filtered = await filter_products_async(products, task)
    print(f"  After filter: {len(filtered)} kept")
    if filtered:
        print("  Sample:")
        for p in filtered[:8]:
            print(f"    id={p.id} price={p.price}  {(p.name or '')[:60]}")

    # None of the kept products should be iPhone 14/15/16/17 series
    wrongs = []
    for p in filtered:
        low = (p.name or "").lower()
        for bad in ("iphone 14", "iphone 15", "iphone 16", "iphone 17", "айфон 14", "айфон 15", "айфон 16", "айфон 17"):
            if bad in low:
                wrongs.append((p.id, p.name))
                break
    if wrongs:
        print("\n  !!! LEAKS FOUND !!!")
        for pid, pname in wrongs:
            print(f"    - id={pid} {pname!r}")
        sys.exit(2)
    print("\n  No wrong-generation leaks.")


if __name__ == "__main__":
    asyncio.run(main())
