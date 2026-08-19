"""Server-side diagnostic: dump tasks + products + price history."""
import asyncio
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from database.db import AsyncSessionLocal
from database.models.search_task import SearchTask
from database.models.product import Product


async def main():
    async with AsyncSessionLocal() as s:
        r = await s.execute(
            select(SearchTask)
            .options(selectinload(SearchTask.exclude_words))
            .order_by(SearchTask.id)
        )
        tasks = r.scalars().all()
        print(f"== tasks ({len(tasks)}) ==")
        for t in tasks:
            excl = ",".join(w.word for w in t.exclude_words)
            print(
                f"  task {t.id} active={t.is_active} user={t.user_id} "
                f"query={t.query!r} range={t.price_min}-{t.price_max} "
                f"last_check={t.last_check} exclude={excl!r}"
            )

        total_products = await s.scalar(select(func.count(Product.id)))
        print(f"== products in DB total: {total_products} ==")
        rp = await s.execute(select(Product).order_by(Product.id.desc()).limit(20))
        for p in rp.scalars():
            name = (p.name or "")[:50]
            print(f"  product id={p.id} wb_id={p.wb_id} user={p.user_id} name={name}")


if __name__ == "__main__":
    asyncio.run(main())
