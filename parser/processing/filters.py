"""Product filters."""
import asyncio
from threading import Lock
from typing import List, Optional, Tuple
import re
from parser.wb.wb_models import WBProduct
from database.models.search_task import SearchTask
from database.models.task_exclude_word import TaskExcludeWord
from core.logger import logger
from core.config import config

try:
    from sentence_transformers import SentenceTransformer
except Exception:  # pragma: no cover - defensive fallback for runtime env issues
    SentenceTransformer = None


_model_lock = Lock()
_inference_lock = Lock()
_relevance_model = None


def normalize_text_for_relevance(text: str) -> str:
    """Unify Latin/Cyrillic and storage spelling so query matches WB titles.

    Examples: ``512 Гб`` / ``512гб`` / ``512 GB`` → ``512gb``; ``айфон`` → ``iphone``.
    """
    if not text:
        return ""
    s = text.lower().strip()
    s = re.sub(r"\bайфон\b", "iphone", s)
    s = re.sub(
        r"(\d+)\s*гигабайт(?:а|ов)?\b",
        r"\1gb",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"(\d+)\s*гб\b", r"\1gb", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+)\s*gb\b", r"\1gb", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+)\s*тб\b", r"\1tb", s, flags=re.IGNORECASE)
    s = re.sub(r"(\d+)\s*tb\b", r"\1tb", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def contains_excluded_words(
    product: WBProduct,
    exclude_words: List[TaskExcludeWord],
) -> bool:
    """Check if product name contains an excluded term at word boundaries.

    Historically this was substring matching, which over-matched: excluding
    "case" also removed "showcase", and excluding "кейс" removed "кейсом".
    We anchor on word boundaries via ``\\b`` (Python's ``re`` treats Cyrillic
    as word chars by default in Py3).

    Both sides go through the same relevance-style normalization
    (``айфон → iphone``, ``512 ГБ → 512gb``) so users can write exclude words
    in either language/spelling. Without this, exclude=``айфон`` does not catch
    a card titled ``iPhone 17 чехол`` — relevance and exclude live on different
    planets, and stuffed listings slip through.
    """
    if not exclude_words:
        return False

    product_name_norm = normalize_text_for_relevance(product.name)

    for exclude_word in exclude_words:
        word = (exclude_word.word or "").strip()
        if not word:
            continue
        word_norm = normalize_text_for_relevance(word)
        if not word_norm:
            continue
        pattern = r"\b" + re.escape(word_norm) + r"\b"
        if re.search(pattern, product_name_norm, flags=re.IGNORECASE | re.UNICODE):
            return True

    return False


def _get_relevance_model():
    """Lazy-load sentence-transformers model once per process."""
    global _relevance_model
    if _relevance_model is not None:
        return _relevance_model
    if SentenceTransformer is None:
        return None

    with _model_lock:
        if _relevance_model is not None:
            return _relevance_model
        try:
            _relevance_model = SentenceTransformer(config.RELEVANCE_AI_MODEL_NAME)
            logger.info(
                "AI relevance model loaded: %s (threshold=%s)",
                config.RELEVANCE_AI_MODEL_NAME,
                config.RELEVANCE_AI_THRESHOLD,
            )
        except Exception as e:
            logger.error(
                "Failed to load AI relevance model '%s': %s",
                config.RELEVANCE_AI_MODEL_NAME,
                e,
            )
            _relevance_model = None
    return _relevance_model


_NUMERIC_TOKEN_RE = re.compile(r"\b\d+(?:gb|tb)?\b", re.UNICODE)
_STORAGE_TOKEN_RE = re.compile(r"^(\d+)(gb|tb)$", re.IGNORECASE)


def _query_numeric_tokens(query: str) -> List[str]:
    """Numeric tokens in the (normalized) query: model generation, storage, etc.

    Examples: ``"iPhone 13 Pro 512 ГБ"`` → ``["13", "512gb"]``.
    Used as a hard gate in relevance decisions — a query for iPhone 13 must
    not match iPhone 14 even if every other token overlaps.
    """
    return _NUMERIC_TOKEN_RE.findall(normalize_text_for_relevance(query))


def _token_present_in_product(token: str, normalized_product: str) -> bool:
    """Check one query token against the (already-normalized) product name.

    Storage tokens (``256gb`` / ``1tb``) are matched leniently: a bare digit
    in the product (``"iPhone 17 256 eSIM"``) is accepted as a storage hint.
    Real selling listings often write storage as ``"256 eSIM"`` / ``"256 esim"``
    — the unit is implied. Without this, ~14 % of legitimate iPhone 17 256 GB
    cards in the live WB feed get rejected by the numeric gate even though
    the AI relevance score sits at 0.89-0.91. The bare-digit branch already
    refuses digit-prefix ambiguity (the negative lookahead/lookbehind), so
    "256" cannot collide with another product's "256GB-of-something-else".
    """
    storage_match = _STORAGE_TOKEN_RE.match(token)
    if storage_match:
        digit = storage_match.group(1)
        # Two acceptable forms: explicit "256gb" anywhere, or bare "256" not
        # glued to another digit/letter (so "1256" or "256kbps" don't count).
        explicit = r"\b" + re.escape(token) + r"\b"
        bare = rf"(?<!\d){re.escape(digit)}(?:gb|tb)?(?!\w)"
        return bool(
            re.search(explicit, normalized_product, flags=re.IGNORECASE | re.UNICODE)
            or re.search(bare, normalized_product, flags=re.IGNORECASE | re.UNICODE)
        )

    if token.isdigit():
        # Bare digit: allow optional gb/tb suffix, reject digit-prefix ambiguity
        pattern = rf"(?<!\d){re.escape(token)}(?:gb|tb)?(?!\w)"
    else:
        pattern = r"\b" + re.escape(token) + r"\b"
    return bool(re.search(pattern, normalized_product, flags=re.IGNORECASE | re.UNICODE))


def _missing_query_numerics(product_name: str, query: str) -> List[str]:
    """Return numeric tokens from the query that are absent from product name."""
    if not query or not product_name:
        return []
    normalized_product = normalize_text_for_relevance(product_name)
    return [
        token
        for token in _query_numeric_tokens(query)
        if not _token_present_in_product(token, normalized_product)
    ]


def _keyword_relevance_ratio(product_name: str, query: str) -> Tuple[float, int, int]:
    """Return (ratio, matched_words, total_significant_words) for query→name match.

    Empty query / empty name -> ratio 1.0 (treated as "no constraint").
    """
    if not query or not product_name:
        return 1.0, 0, 0

    query_lower = normalize_text_for_relevance(query)
    product_name_lower = normalize_text_for_relevance(product_name)

    query_words = re.findall(r"\b\w+\b", query_lower, flags=re.UNICODE)
    significant_words = [w for w in query_words if len(w) >= 3]

    if not significant_words:
        # Short query → require whole-word presence of the full query text
        pattern = r"\b" + re.escape(query_lower) + r"\b"
        match = bool(re.search(pattern, product_name_lower, flags=re.UNICODE))
        return (1.0 if match else 0.0), int(match), 1

    matched_words = 0
    for word in significant_words:
        if word.isdigit():
            # After normalization, storage is "512gb"; still allow bare "512" in query
            pattern = rf"(?<!\d){re.escape(word)}(?:gb|tb)?(?!\w)"
        else:
            pattern = r"\b" + re.escape(word) + r"\b"
        if re.search(pattern, product_name_lower, flags=re.IGNORECASE | re.UNICODE):
            matched_words += 1

    ratio = matched_words / len(significant_words)
    return ratio, matched_words, len(significant_words)


def _keyword_relevance(product_name: str, query: str) -> bool:
    """Back-compat lexical relevance gate (≥50% of significant words, min 2 of 3+)."""
    ratio, matched, total = _keyword_relevance_ratio(product_name, query)
    if total == 0:
        return ratio >= 1.0

    if total <= 2:
        threshold_matched = total
    else:
        # >=50%, rounded up
        threshold_matched = max(2, (total + 1) // 2)

    is_relevant = matched >= threshold_matched
    if not is_relevant:
        logger.debug(
            "Product filtered by keyword relevance: '%s' "
            "(matched %s/%s words from query: '%s')",
            product_name, matched, total, query,
        )
    return is_relevant


def is_relevant_to_query(product: WBProduct, query: str) -> bool:
    """Backward-compatible lexical relevance checker used by tests."""
    return _keyword_relevance(product.name, query)


def _ai_relevance_scores(query: str, product_names: List[str]) -> Optional[List[float]]:
    """Compute AI relevance cosine scores for query and product names."""
    model = _get_relevance_model()
    if model is None:
        return None

    try:
        query_input = f"query: {normalize_text_for_relevance(query)}"
        doc_inputs = [
            f"passage: {normalize_text_for_relevance(name)}"
            for name in product_names
        ]
        # sentence-transformers/torch work is synchronous and CPU-heavy. This
        # function is called via asyncio.to_thread; serialize model inference
        # to avoid concurrent torch calls exhausting CPU on the parser host.
        with _inference_lock:
            query_emb = model.encode(
                [query_input],
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            doc_embs = model.encode(
                doc_inputs,
                convert_to_numpy=True,
                normalize_embeddings=True,
                batch_size=config.RELEVANCE_AI_BATCH_SIZE,
                show_progress_bar=False,
            )
        query_vec = query_emb[0].tolist() if hasattr(query_emb[0], "tolist") else query_emb[0]
        scores: List[float] = []
        for doc in doc_embs:
            doc_vec = doc.tolist() if hasattr(doc, "tolist") else doc
            scores.append(float(sum(float(a) * float(b) for a, b in zip(doc_vec, query_vec))))
        return scores
    except Exception as e:
        logger.error("AI relevance scoring failed: %s", e)
        return None


def price_in_range(
    product: WBProduct,
    price_min: Optional[int],
    price_max: Optional[int],
) -> bool:
    """Check if product price is in range.

    When price is unknown (``None``) we now let the product pass with a warning.
    Previously we dropped it silently, which caused the "8 on WB → 1 in bot"
    regression when Cards API returned partial batches. Downstream code
    (event_detector) still needs a price to build a meaningful notification,
    so this only relaxes the filter, not the notification contract.
    """
    if price_min is None or price_max is None:
        return True

    if product.price is None:
        logger.warning(
            "Product %s (%s) has no price — skipping price-range gate to avoid silent drop",
            product.id,
            (product.name or "")[:50],
        )
        return True

    return price_min <= product.price <= price_max


def _decide_relevance(
    product_name: str,
    query: str,
    ai_score: Optional[float],
) -> Tuple[bool, str]:
    """Hybrid relevance decision.

    Returns ``(passes, reason)``. Passes when either:
    - lexical match is strong (>= RELEVANCE_LEXICAL_STRONG_RATIO), or
    - AI score is >= RELEVANCE_AI_THRESHOLD.

    When AI is unavailable we fall back to the legacy keyword gate.
    """
    if not query:
        return True, "empty_query"

    # Hard gate: every numeric token from the query must appear in the
    # product name. Kills iPhone 14 matches on an "iPhone 13" query where
    # short-digit tokens were otherwise ignored by the lexical scorer.
    missing_nums = _missing_query_numerics(product_name, query)
    if missing_nums:
        return False, f"missing_numeric({','.join(missing_nums)})"

    ratio, matched, total = _keyword_relevance_ratio(product_name, query)

    strong_ratio = config.RELEVANCE_LEXICAL_STRONG_RATIO
    if ratio >= strong_ratio and total > 0:
        return True, f"lexical_strong({matched}/{total})"

    if ai_score is not None:
        if ai_score >= config.RELEVANCE_AI_THRESHOLD:
            return True, f"ai({ai_score:.3f})"
        return False, f"ai_below({ai_score:.3f}<{config.RELEVANCE_AI_THRESHOLD:.3f}, lex={ratio:.2f})"

    # AI unavailable → use legacy keyword threshold
    passes = _keyword_relevance(product_name, query)
    return passes, f"lexical_fallback(ratio={ratio:.2f})"


async def _maybe_deepseek_rerank(
    query: str,
    exclude_words: List[TaskExcludeWord],
    borderline: List[Tuple[int, WBProduct]],
) -> Optional[List[bool]]:
    """Call DeepSeek on borderline products if enabled; returns per-item bool or None.

    Kept behind a config flag because it's an external paid API call. Failures
    fall through to the local AI / lexical decision (best-effort enhancement).
    """
    if not config.DEEPSEEK_ENABLED or not config.DEEPSEEK_API_KEY or not borderline:
        return None

    try:
        from parser.ai.deepseek_client import deepseek_client
    except Exception as e:
        logger.warning("DeepSeek client unavailable: %s", e)
        return None

    names = [p.name for _, p in borderline]
    exclude_terms = [w.word for w in exclude_words if getattr(w, "word", None)]

    try:
        return await deepseek_client.classify_batch(
            query=query,
            product_names=names,
            exclude_words=exclude_terms,
        )
    except Exception as e:
        logger.warning("DeepSeek rerank failed: %s — falling back to local decision", e)
        return None


def _apply_price_stage(
    products: List[WBProduct],
    stage: List[str],
    price_min: Optional[int],
    price_max: Optional[int],
) -> Tuple[List[WBProduct], int]:
    filtered: List[WBProduct] = []
    price_filtered = 0
    for idx, product in enumerate(products):
        if stage[idx] != "ok":
            continue
        if not price_in_range(product, price_min, price_max):
            price_filtered += 1
            continue
        filtered.append(product)
    return filtered, price_filtered


def filter_products_light(
    products: List[WBProduct],
    task: SearchTask,
) -> List[WBProduct]:
    """Fast filter for hot cycle: exclude words + price range only (no AI)."""
    filtered: List[WBProduct] = []
    for product in products:
        if contains_excluded_words(product, task.exclude_words):
            continue
        if not price_in_range(product, task.price_min, task.price_max):
            continue
        filtered.append(product)
    return filtered


def filter_products_seed_fast(
    products: List[WBProduct],
    task: SearchTask,
) -> List[WBProduct]:
    """Fast deterministic seed filter without AI/model loading.

    The first notification is latency-sensitive. Numeric tokens and the
    existing lexical gate still prevent obvious mismatches; full AI filtering
    remains available to hot/deep processing outside this critical path.
    """
    filtered: List[WBProduct] = []
    for product in products:
        if contains_excluded_words(product, task.exclude_words):
            continue
        if not price_in_range(product, task.price_min, task.price_max):
            continue
        if _missing_query_numerics(product.name, task.query):
            continue
        if not _keyword_relevance(product.name, task.query):
            continue
        filtered.append(product)
    return filtered


def _log_stats(query: str, filtered: int, relevance: int, excluded: int, price: int) -> None:
    if relevance or excluded or price:
        logger.info(
            f"Filtering stats for query '{query}': {filtered} passed, "
            f"{relevance} filtered by relevance, "
            f"{excluded} by exclude words, {price} by price range"
        )


def _decide_stages(
    products: List[WBProduct],
    task: SearchTask,
    ai_scores: Optional[List[float]],
) -> Tuple[List[str], List[Tuple[int, WBProduct]]]:
    stage: List[str] = []
    borderline: List[Tuple[int, WBProduct]] = []
    margin = config.DEEPSEEK_BORDERLINE_MARGIN
    threshold = config.RELEVANCE_AI_THRESHOLD
    for idx, product in enumerate(products):
        if contains_excluded_words(product, task.exclude_words):
            stage.append("excluded")
            continue

        ai_score = ai_scores[idx] if ai_scores is not None else None
        passes, reason = _decide_relevance(product.name, task.query, ai_score)
        stage.append("ok" if passes else "relevance")
        if not passes:
            logger.debug(
                "Filtered by relevance: '%s' (%s, query='%s')",
                product.name, reason, task.query,
            )
        if ai_score is not None and config.DEEPSEEK_ENABLED:
            in_band = threshold - margin <= ai_score <= threshold + margin
            # Keyword-stuffing trap: lexical_strong fired (товар прошёл просто
            # потому, что в названии есть все слова запроса), но семантический
            # score говорит "это совсем другое". Типичный кейс — кроссовки/чехлы
            # с напиханным "iPhone 17 256GB" в SEO-заголовке. Без DeepSeek такие
            # проскакивают полностью; при low-AI-score они вне borderline-band,
            # поэтому отдельно отлавливаем их здесь.
            suspect_lexical = (
                passes
                and reason.startswith("lexical_strong")
                and ai_score < threshold - margin
            )
            if in_band or suspect_lexical:
                borderline.append((idx, product))
    return stage, borderline


async def filter_products_async(
    products: List[WBProduct],
    task: SearchTask,
) -> List[WBProduct]:
    """Async pipeline with optional DeepSeek rerank (used from async callers)."""
    if not products:
        return []

    ai_scores: Optional[List[float]] = None
    if config.RELEVANCE_AI_ENABLED and task.query:
        # Never block the parser event loop with model loading/inference.
        ai_scores = await asyncio.to_thread(
            _ai_relevance_scores,
            task.query,
            [p.name for p in products],
        )

    stage, borderline = _decide_stages(products, task, ai_scores)

    if borderline:
        deep_results = await _maybe_deepseek_rerank(task.query, task.exclude_words, borderline)
        if deep_results is not None and len(deep_results) == len(borderline):
            flips = 0
            unknown = 0
            for (idx, product), is_match in zip(borderline, deep_results):
                # is_match=None — DeepSeek не смог классифицировать (HTTP-ошибка,
                # парсинг ответа, и т.п.). Сохраняем локальное решение, чтобы
                # сбой внешнего API не превращал отвергнутые товары в одобренные.
                if is_match is None:
                    unknown += 1
                    continue
                new_stage = "ok" if is_match else "relevance"
                if stage[idx] != new_stage:
                    flips += 1
                    logger.info(
                        f"DeepSeek rerank flipped '{product.name[:60]}': "
                        f"{stage[idx]} → {new_stage}"
                    )
                stage[idx] = new_stage
            logger.info(
                f"DeepSeek rerank: {len(borderline)} borderline items checked, "
                f"{flips} flipped, {unknown} unresolved (kept local decision)"
            )

    filtered, price_filtered = _apply_price_stage(products, stage, task.price_min, task.price_max)
    excluded_filtered = sum(1 for s in stage if s == "excluded")
    relevance_filtered = sum(1 for s in stage if s == "relevance")
    _log_stats(task.query, len(filtered), relevance_filtered, excluded_filtered, price_filtered)
    return filtered


def filter_products(
    products: List[WBProduct],
    task: SearchTask,
) -> List[WBProduct]:
    """Filter products by task criteria.

    Pipeline: exclude words → hybrid relevance (lexical strong / AI threshold)
    → optional DeepSeek rerank for borderline items → price range.
    """
    """Sync filter pipeline (no DeepSeek). Prefer :func:`filter_products_async`
    from async callers so the optional DeepSeek rerank can run."""
    if not products:
        return []

    ai_scores: Optional[List[float]] = None
    if config.RELEVANCE_AI_ENABLED and task.query:
        ai_scores = _ai_relevance_scores(task.query, [p.name for p in products])

    stage, _borderline = _decide_stages(products, task, ai_scores)
    filtered, price_filtered = _apply_price_stage(products, stage, task.price_min, task.price_max)
    excluded_filtered = sum(1 for s in stage if s == "excluded")
    relevance_filtered = sum(1 for s in stage if s == "relevance")
    _log_stats(task.query, len(filtered), relevance_filtered, excluded_filtered, price_filtered)
    return filtered
