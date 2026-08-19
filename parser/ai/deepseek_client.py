"""DeepSeek (via OpenRouter) relevance classifier.

Called as an optional re-ranker for borderline products after the local
sentence-transformers pass. Keeps costs predictable via batching + LRU cache.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from collections import OrderedDict
from typing import Iterable, List, Optional

import httpx

from core.config import config
from core.logger import logger


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())


class _LRUCache:
    """Tiny thread-unsafe LRU. DeepSeek calls are awaited sequentially here."""

    def __init__(self, max_size: int):
        self._store: "OrderedDict[str, bool]" = OrderedDict()
        self._max = max_size

    def get(self, key: str) -> Optional[bool]:
        if key not in self._store:
            return None
        self._store.move_to_end(key)
        return self._store[key]

    def set(self, key: str, value: bool) -> None:
        self._store[key] = value
        self._store.move_to_end(key)
        while len(self._store) > self._max:
            self._store.popitem(last=False)


def _cache_key(query: str, exclude_words: Iterable[str], name: str) -> str:
    material = json.dumps(
        {
            "q": _norm(query),
            "e": sorted(_norm(w) for w in exclude_words if w),
            "n": _norm(name),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha1(material.encode("utf-8")).hexdigest()


_SYSTEM_PROMPT = (
    "You classify whether Wildberries product titles match a user's search query. "
    "Respond with ONLY valid JSON matching the schema: "
    '{"results": [{"i": <1-based index>, "match": <true|false>}, ...]}. '
    "Return exactly one object per input product, in the same order. "
    "A product matches iff its title clearly refers to the same category/model/variant "
    "as the query AND the title does not contain any of the exclude words as meaningful terms. "
    "Accessories, cases, covers, stands etc. do NOT match queries for the main device."
)


class DeepSeekClient:
    """OpenRouter-compatible chat completions client for relevance classification."""

    def __init__(self) -> None:
        self._cache = _LRUCache(config.DEEPSEEK_CACHE_SIZE)

    def _build_user_prompt(
        self,
        query: str,
        exclude_words: List[str],
        names: List[str],
    ) -> str:
        lines = [f'Query: "{query}"']
        if exclude_words:
            lines.append("Exclude words: " + ", ".join(f'"{w}"' for w in exclude_words))
        lines.append("Products:")
        for idx, name in enumerate(names, start=1):
            lines.append(f"{idx}. {name}")
        lines.append(
            "Return JSON with one result per product, in order, using 1-based index."
        )
        return "\n".join(lines)

    async def _call_openrouter(
        self,
        query: str,
        exclude_words: List[str],
        names: List[str],
    ) -> Optional[List[bool]]:
        if not config.DEEPSEEK_API_KEY:
            return None
        payload = {
            "model": config.DEEPSEEK_MODEL,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": self._build_user_prompt(query, exclude_words, names)},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {config.DEEPSEEK_API_KEY}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/ArturP2002/WB_parser_tg_bot",
            "X-Title": "WB Parser Bot",
        }
        url = f"{config.DEEPSEEK_BASE_URL.rstrip('/')}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=config.DEEPSEEK_TIMEOUT) as client:
                resp = await client.post(url, json=payload, headers=headers)
            if resp.status_code >= 400:
                logger.warning(
                    "DeepSeek HTTP %s for %s products: %s",
                    resp.status_code, len(names), resp.text[:200],
                )
                return None
            data = resp.json()
            content = (
                data.get("choices", [{}])[0].get("message", {}).get("content", "")
            )
            parsed = json.loads(content) if content else {}
            results_raw = parsed.get("results") if isinstance(parsed, dict) else None
            if not isinstance(results_raw, list):
                logger.warning("DeepSeek returned non-list results: %r", content[:200])
                return None
            decisions: List[bool] = [False] * len(names)
            for item in results_raw:
                if not isinstance(item, dict):
                    continue
                idx = item.get("i") or item.get("index")
                match = item.get("match")
                if isinstance(idx, int) and 1 <= idx <= len(names) and isinstance(match, bool):
                    decisions[idx - 1] = match
            return decisions
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            logger.warning("DeepSeek call failed: %s", e)
            return None

    async def classify_batch(
        self,
        query: str,
        product_names: List[str],
        exclude_words: Optional[List[str]] = None,
    ) -> List[Optional[bool]]:
        """Classify each product name as match/not-match for the query.

        Returns a list aligned with ``product_names``. Per-item value semantics:
        - ``True`` / ``False`` — DeepSeek's verdict.
        - ``None`` — DeepSeek could not classify (HTTP error, malformed JSON,
          missing API key). Caller is expected to fall back to the local
          decision rather than treat the product as a match. Earlier this
          returned ``True`` on failure to "не уронить хорошие" товары, but it
          had the opposite effect on the borderline set: items the local layer
          had already rejected were silently revived as matches whenever
          OpenRouter returned 429 or 5xx. Now we surface the uncertainty.
        """
        exclude_words = list(exclude_words or [])

        # 1) Cache lookup
        results: List[Optional[bool]] = [None] * len(product_names)
        uncached_indices: List[int] = []
        uncached_names: List[str] = []

        for i, name in enumerate(product_names):
            key = _cache_key(query, exclude_words, name)
            cached = self._cache.get(key)
            if cached is None:
                uncached_indices.append(i)
                uncached_names.append(name)
            else:
                results[i] = cached

        # 2) Batch API calls for uncached
        batch_size = max(1, config.DEEPSEEK_BATCH_SIZE)
        for start in range(0, len(uncached_names), batch_size):
            batch = uncached_names[start:start + batch_size]
            batch_idx = uncached_indices[start:start + batch_size]

            decisions = await self._call_openrouter(query, exclude_words, batch)
            if decisions is None:
                # Sentinel: leave results[gi] as None so the caller preserves
                # the local decision instead of upgrading rejects to matches.
                continue
            for gi, decision in zip(batch_idx, decisions):
                results[gi] = decision
                key = _cache_key(query, exclude_words, product_names[gi])
                self._cache.set(key, decision)

        return results


deepseek_client = DeepSeekClient()
