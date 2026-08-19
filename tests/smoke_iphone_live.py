"""Live smoke-test для нового фильтра (тестируем точность по iPhone).

Не часть pytest — запускается вручную:
    python tests/smoke_iphone_live.py

Что делает:
1. Идёт в реальный WB по запросу "iPhone 17 256 Gb" в диапазоне 500..200_000.
2. Считает AI-score (multilingual-e5-small) для всех названий.
3. Печатает построчно: цена, AI-score, lexical-ratio, что решил локальный
   гибрид + reason.
4. Если есть OPENROUTER_API_KEY — гонит borderline + suspect_lexical через
   DeepSeek и показывает каждый flip.
5. В конце — компактная сводка кого пропустили, кого зарезали.

В процессе диагностируется обе исправленные дыры:
- стуффинг с lexical_strong и низким AI-score попадает в DeepSeek;
- сбой DeepSeek не оживляет отвергнутых товаров.
"""
from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import dataclass, field
from typing import List, Optional

# Windows console по умолчанию cp1251 — эмодзи валятся UnicodeEncodeError'ом.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


# Включаем DeepSeek и грузим ключ ДО импорта core.config — иначе config
# зафиксирует DEEPSEEK_ENABLED=false на момент импорта.
os.environ.setdefault("DEEPSEEK_ENABLED", "true")
os.environ.setdefault(
    "OPENROUTER_API_KEY",
    "",
)
os.environ.setdefault("RELEVANCE_AI_ENABLED", "true")
os.environ.setdefault("LOG_LEVEL", "INFO")

# core.config валидирует TELEGRAM_BOT_TOKEN — для смоук-теста он не нужен,
# но импорт filters → config дёргает Config() конструктор без validate(),
# так что просто проставим любое непустое значение.
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "smoke-test-no-telegram")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://stub:stub@localhost:5432/stub")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.config import config  # noqa: E402
from parser.processing.filters import (  # noqa: E402
    _ai_relevance_scores,
    _decide_relevance,
    _keyword_relevance_ratio,
    contains_excluded_words,
    filter_products_async,
)
from parser.wb.wb_api import wb_api  # noqa: E402


@dataclass
class _FakeExcludeWord:
    word: str


@dataclass
class _FakeTask:
    id: int = 1
    user_id: int = 1
    query: str = ""
    price_min: Optional[int] = None
    price_max: Optional[int] = None
    exclude_words: List[_FakeExcludeWord] = field(default_factory=list)


QUERY = os.environ.get("SMOKE_QUERY", "iPhone 17 256 Gb")
PRICE_MIN = int(os.environ.get("SMOKE_PRICE_MIN", "500"))
PRICE_MAX = int(os.environ.get("SMOKE_PRICE_MAX", "200000"))


def _short(name: str, n: int = 70) -> str:
    return name if len(name) <= n else name[: n - 1] + "…"


async def main() -> None:
    print("=" * 90)
    print(f"WB live smoke-test")
    print(f"  query:      {QUERY!r}")
    print(f"  price:      {PRICE_MIN}..{PRICE_MAX}")
    print(
        f"  config:     RELEVANCE_AI_ENABLED={config.RELEVANCE_AI_ENABLED} "
        f"AI_THRESHOLD={config.RELEVANCE_AI_THRESHOLD} "
        f"DEEPSEEK_ENABLED={config.DEEPSEEK_ENABLED} "
        f"BORDERLINE_MARGIN={config.DEEPSEEK_BORDERLINE_MARGIN}"
    )
    print(f"  deepseek:   key_set={bool(config.DEEPSEEK_API_KEY)} model={config.DEEPSEEK_MODEL}")
    print("=" * 90)

    # 1) WB API
    products = await wb_api.search_all_pages(QUERY)
    print(f"\nWB вернул {len(products)} товаров (после dedup по id).")
    if not products:
        print("Нечего фильтровать — выходим.")
        return

    # 2) AI scores (для диагностической печати ДО фильтра)
    ai_scores = _ai_relevance_scores(QUERY, [p.name for p in products])
    if ai_scores is None:
        print("[!] AI relevance модель недоступна — будет lexical-fallback.")
        ai_scores = [None] * len(products)  # type: ignore[list-item]

    # 3) Постройно — что решает локальная логика
    threshold = config.RELEVANCE_AI_THRESHOLD
    margin = config.DEEPSEEK_BORDERLINE_MARGIN
    print()
    print(f"{'#':>3}  {'price':>8}  {'ai':>5}  {'lex':>4}  decision")
    print("-" * 90)
    suspect_lexical_indices: List[int] = []
    in_band_indices: List[int] = []
    locally_ok: List[int] = []
    locally_rejected: List[int] = []
    for idx, product in enumerate(products):
        ai = ai_scores[idx]
        ratio, matched, total = _keyword_relevance_ratio(product.name, QUERY)
        passes, reason = _decide_relevance(product.name, QUERY, ai)

        marker = " "
        if ai is not None and config.DEEPSEEK_ENABLED:
            in_band = threshold - margin <= ai <= threshold + margin
            suspect = (
                passes
                and reason.startswith("lexical_strong")
                and ai < threshold - margin
            )
            if in_band:
                in_band_indices.append(idx)
                marker = "B"  # borderline
            elif suspect:
                suspect_lexical_indices.append(idx)
                marker = "S"  # suspect lexical_strong
        if passes:
            locally_ok.append(idx)
        else:
            locally_rejected.append(idx)

        ai_s = f"{ai:.2f}" if ai is not None else " --- "
        print(
            f"{idx:>3}  {str(product.price or '?'):>8}  {ai_s:>5}  "
            f"{matched}/{total:<2} {marker} {('OK ' if passes else 'REL')} "
            f"{reason}  ::  {_short(product.name)}"
        )

    print(
        f"\nЛокальный итог: {len(locally_ok)} OK, {len(locally_rejected)} REL. "
        f"DeepSeek-кандидаты: {len(in_band_indices)} borderline + "
        f"{len(suspect_lexical_indices)} suspect_lexical."
    )

    # 4) Прогоняем тот же набор через продакшен-пайплайн (вместе с DeepSeek
    # и price-gate) — чтобы убедиться, что результат сходится.
    task = _FakeTask(
        query=QUERY,
        price_min=PRICE_MIN,
        price_max=PRICE_MAX,
        exclude_words=[],
    )
    print("\nЗапускаю filter_products_async (полный пайплайн)…")
    final = await filter_products_async(products, task)
    print(f"Финал: {len(final)} товара(ов) прошло пайплайн.\n")

    final_ids = {p.id for p in final}
    for idx, product in enumerate(products):
        kept = product.id in final_ids
        if kept:
            continue
        # покажем только зарезанных, чтобы было ясно, кого мы дропнули
        ai = ai_scores[idx]
        ai_s = f"{ai:.2f}" if ai is not None else " --- "
        print(
            f"  [DROP] ai={ai_s}  price={product.price}  ::  {_short(product.name)}"
        )
    print()
    print(f"=== ИТОГ ===")
    print(f"  WB:                {len(products)}")
    print(f"  Локально OK:       {len(locally_ok)}  (REL: {len(locally_rejected)})")
    print(f"  borderline-band:   {len(in_band_indices)}")
    print(f"  suspect_lexical:   {len(suspect_lexical_indices)}  (новый отлов keyword-stuffing)")
    print(f"  Прошло пайплайн:   {len(final)}")


if __name__ == "__main__":
    asyncio.run(main())
