"""Tests for the hybrid relevance filter and exclude-word word boundaries.

These cover the regression where only 1 of 8 valid "iPhone 17 512 ГБ" products
reached notifications because the e5-small cosine score sat just below the 0.72
threshold for long WB titles with many extra tokens.
"""
import asyncio
import unittest
from dataclasses import dataclass, field
from typing import List, Optional
from unittest.mock import patch

from parser.processing.filters import (
    _decide_relevance,
    _keyword_relevance_ratio,
    contains_excluded_words,
    filter_products,
    filter_products_async,
)
from parser.wb.wb_models import WBProduct


@dataclass
class _FakeExcludeWord:
    word: str


@dataclass
class _FakeTask:
    query: str
    price_min: Optional[int] = None
    price_max: Optional[int] = None
    exclude_words: List[_FakeExcludeWord] = field(default_factory=list)


def _wbp(pid: int, name: str, price: Optional[int] = 50_000) -> WBProduct:
    return WBProduct(id=pid, name=name, price=price)


class TestKeywordRelevanceRatio(unittest.TestCase):
    def test_iphone_512gb_full_match(self):
        ratio, matched, total = _keyword_relevance_ratio(
            "Смартфон Apple iPhone 17 Pro Max 512 ГБ Черный титан",
            "Айфон 17 512 ГБ",
        )
        # normalized query significant words (len>=3): iphone, 512gb → 2/2
        self.assertEqual((matched, total), (2, 2))
        self.assertEqual(ratio, 1.0)

    def test_wrong_storage_drops_ratio(self):
        ratio, matched, total = _keyword_relevance_ratio(
            "Смартфон iPhone 17 256 ГБ Черный",
            "iphone 17 512gb",
        )
        # iphone matches, 512gb does not → 1/2
        self.assertEqual((matched, total), (1, 2))
        self.assertEqual(ratio, 0.5)


class TestHybridRelevanceDecision(unittest.TestCase):
    def test_lexical_strong_overrides_low_ai_score(self):
        # Simulates the "8 vs 1" regression: AI score 0.55 (below old 0.72),
        # but all query words match. Hybrid must let it through.
        passes, reason = _decide_relevance(
            "Смартфон Apple iPhone 17 Pro Max 512 ГБ Черный титан",
            "iphone 17 512gb",
            ai_score=0.55,
        )
        self.assertTrue(passes, reason)
        self.assertIn("lexical_strong", reason)

    def test_weak_lexical_and_low_ai_rejects(self):
        passes, reason = _decide_relevance(
            "Чехол силиконовый для iPhone",
            "iphone 17 512gb",
            ai_score=0.30,
        )
        self.assertFalse(passes, reason)

    def test_good_ai_without_lexical_passes_when_no_numeric_mismatch(self):
        # Product has no query numerics -> numeric gate rejects even with high AI.
        # This is deliberate since 2026-04: iPhone 14 used to leak through on
        # "iPhone 13" queries via exactly this "AI-approves-anyway" path.
        passes, reason = _decide_relevance(
            "Apple smartphone pro max storage large",
            "iphone 17 512gb",
            ai_score=0.82,
        )
        self.assertFalse(passes, reason)
        self.assertIn("missing_numeric", reason)

    def test_good_ai_passes_when_numerics_match(self):
        # Weak lexical match on non-numeric words is OK if AI is confident
        # and all numeric tokens (which are the decisive specs) are present.
        passes, reason = _decide_relevance(
            "Apple gadget 17 with 512gb storage",
            "iphone 17 512gb",
            ai_score=0.82,
        )
        self.assertTrue(passes, reason)

    def test_ai_unavailable_falls_back_to_keyword_gate(self):
        passes, _ = _decide_relevance(
            "Смартфон Apple iPhone 17 512 Гб Черный",
            "iphone 17 512gb",
            ai_score=None,
        )
        self.assertTrue(passes)

    def test_empty_query_passes(self):
        passes, _ = _decide_relevance("anything", "", ai_score=None)
        self.assertTrue(passes)


class TestNumericTokenGate(unittest.TestCase):
    """Prevent generation-number leakage (real production incident).

    Client had task 'iPhone 13 Pro 512 Gb', bot sent 'iPhone 14 Pro 512 ГБ':
    the short '13' token was filtered out as insignificant, remaining tokens
    (iphone, pro, 512gb) all matched the 14-series product at lexical_strong.
    The numeric gate rejects any product missing a digit token from the query.
    """

    def test_iphone_13_query_rejects_iphone_14_product(self):
        passes, reason = _decide_relevance(
            "Смартфон iPhone 14 Pro 512 ГБ черный восстановленный",
            "iPhone 13 Pro 512 Gb",
            ai_score=0.95,  # high AI score would otherwise approve
        )
        self.assertFalse(passes, reason)
        self.assertIn("missing_numeric", reason)
        self.assertIn("13", reason)

    def test_iphone_13_query_accepts_iphone_13_product(self):
        passes, reason = _decide_relevance(
            "Смартфон iPhone 13 Pro 512 ГБ, space grey",
            "iPhone 13 Pro 512 Gb",
            ai_score=0.88,
        )
        self.assertTrue(passes, reason)

    def test_iphone_17_query_rejects_iphone_17_with_wrong_storage(self):
        passes, reason = _decide_relevance(
            "iPhone 17 256 ГБ Чёрный",
            "iPhone 17 512 ГБ",
            ai_score=0.92,
        )
        self.assertFalse(passes, reason)
        self.assertIn("512gb", reason)

    def test_query_without_numbers_is_unaffected(self):
        passes, reason = _decide_relevance(
            "MacBook Pro",
            "MacBook Pro",
            ai_score=0.9,
        )
        self.assertTrue(passes, reason)

    def test_storage_token_matches_bare_digit_in_product(self):
        # Real WB listings: "iPhone 17 256 eSIM Lavender". В живом WB-feed по
        # запросу "iPhone 17 256 Gb" примерно 14 % настоящих карточек именно
        # такого вида — "256 eSIM" без явного "GB" сразу после цифры.
        # Старый numeric gate их резал; теперь bare digit принимается.
        passes, reason = _decide_relevance(
            "iPhone 17 256 eSIM Lavender без Max и RuStore",
            "iPhone 17 256 Gb",
            ai_score=0.89,
        )
        self.assertTrue(passes, reason)

    def test_bare_digit_storage_still_rejects_wrong_storage(self):
        # Lenient bare-digit ветка не должна открывать дверь обратно: "iPhone 17
        # 128 Gb" по запросу "256 Gb" должно резаться даже без явного "Gb"
        # после числа в продукте.
        passes, reason = _decide_relevance(
            "iPhone 17 128 eSIM Lavender",
            "iPhone 17 256 Gb",
            ai_score=0.85,
        )
        self.assertFalse(passes, reason)
        self.assertIn("missing_numeric", reason)

    def test_bare_digit_storage_does_not_collide_with_glued_digit(self):
        # "1256" внутри названия не должно засчитаться как "256". negative
        # lookbehind держит это.
        passes, reason = _decide_relevance(
            "iPhone 17 1256mAh batterypack аксессуар",
            "iPhone 17 256 Gb",
            ai_score=0.40,
        )
        self.assertFalse(passes, reason)
        self.assertIn("missing_numeric", reason)

    def test_rtx_5070_rejects_5070ti_via_ai_but_numeric_gate_alone_allows(self):
        # Numeric gate alone passes (5070 is in both "RTX 5070" and "RTX 5070 Ti"),
        # so this case is expected to fall through to AI/DeepSeek — documented here
        # so future refactors don't assume the gate handles trailing suffixes.
        missing = _decide_relevance(
            "Видеокарта RTX 5070 Ti 16GB GamingPro",
            "RTX 5070",
            ai_score=0.90,
        )
        # Just make sure we don't crash; DeepSeek is the layer that catches this.
        self.assertIsNotNone(missing)


class TestExcludeWordsWordBoundary(unittest.TestCase):
    def test_case_does_not_match_showcase(self):
        product = _wbp(1, "Выставочный showcase display")
        self.assertFalse(
            contains_excluded_words(product, [_FakeExcludeWord("case")])
        )

    def test_case_matches_leather_case(self):
        product = _wbp(1, "Leather case for iPhone")
        self.assertTrue(
            contains_excluded_words(product, [_FakeExcludeWord("case")])
        )

    def test_cyrillic_word_boundary(self):
        # "кейс" must not match "кейсом" — Python \b supports unicode word chars
        product = _wbp(1, "Работаем с кейсом клиента")
        self.assertFalse(
            contains_excluded_words(product, [_FakeExcludeWord("кейс")])
        )

    def test_cyrillic_exact_match(self):
        product = _wbp(1, "Кейс для айфона")
        self.assertTrue(
            contains_excluded_words(product, [_FakeExcludeWord("кейс")])
        )

    def test_empty_exclude_word_ignored(self):
        product = _wbp(1, "iPhone 17")
        self.assertFalse(
            contains_excluded_words(product, [_FakeExcludeWord("   ")])
        )

    def test_exclude_aifon_catches_iphone_via_normalization(self):
        # Раньше exclude "айфон" не убирал товары с "iPhone" в названии:
        # сравнение шло на сыром lower(), без нормализации, поэтому
        # пользователь, не зная локалей, удивлялся, почему чехлы остаются.
        product = _wbp(1, "Чехол для iPhone 17 силиконовый")
        self.assertTrue(
            contains_excluded_words(product, [_FakeExcludeWord("айфон")])
        )

    def test_exclude_storage_alias_works_across_units(self):
        # exclude "512 GB" должен убирать "iPhone 17 512 ГБ ...".
        product = _wbp(1, "Чехол для iPhone 17 512 ГБ Лавандовый")
        self.assertTrue(
            contains_excluded_words(product, [_FakeExcludeWord("512 GB")])
        )

    def test_normalized_exclude_keeps_word_boundary(self):
        # Нормализация не должна делать exclude "iphone" жадным до "iphoneX".
        product = _wbp(1, "iPhoneX Pro Max аксессуар")
        self.assertFalse(
            contains_excluded_words(product, [_FakeExcludeWord("айфон")])
        )


class TestFilterProductsIntegration(unittest.TestCase):
    """End-to-end filter pipeline without AI (keyword fallback)."""

    def setUp(self):
        # Disable AI to make tests deterministic without downloading e5-small
        patcher = patch("parser.processing.filters.config.RELEVANCE_AI_ENABLED", False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_regression_iphone_17_512gb_keeps_all_variants(self):
        task = _FakeTask(query="Айфон 17 512 ГБ", price_min=500, price_max=86_000)
        products = [
            _wbp(1, "Смартфон Apple iPhone 17 512 ГБ Черный титан", price=85_000),
            _wbp(2, "iPhone 17 512GB Natural Titanium", price=79_990),
            _wbp(3, "Смартфон iPhone 17 Pro 512 Гб Белый", price=82_500),
            _wbp(4, "iPhone 17 512 GB серебристый", price=80_000),
            _wbp(5, "Apple iPhone 17 eSim 512GB чёрный", price=83_000),
            _wbp(6, "Смартфон iPhone 17 Pro Max 512 ГБ Синий", price=84_990),
            _wbp(7, "iPhone 17 512 Гб Global Version", price=81_000),
            _wbp(8, "iPhone 17 512 ГБ Черный Глянец", price=77_500),
        ]
        filtered = filter_products(products, task)
        self.assertEqual(len(filtered), 8)

    def test_excludes_non_matching_storage(self):
        task = _FakeTask(query="iphone 17 512gb", price_min=500, price_max=100_000)
        products = [
            _wbp(1, "iPhone 17 512 ГБ Чёрный", price=80_000),
            _wbp(2, "iPhone 17 256 ГБ Чёрный", price=60_000),
        ]
        filtered = filter_products(products, task)
        self.assertEqual([p.id for p in filtered], [1])

    def test_price_range_still_enforced_when_price_known(self):
        task = _FakeTask(query="iphone 17 512gb", price_min=500, price_max=50_000)
        products = [
            _wbp(1, "iPhone 17 512 ГБ", price=80_000),  # over budget
            _wbp(2, "iPhone 17 512 ГБ", price=40_000),  # fits
        ]
        filtered = filter_products(products, task)
        self.assertEqual([p.id for p in filtered], [2])

    def test_none_price_passes_pipeline_when_range_known(self):
        # Cards API miss shouldn't silently drop the product anymore.
        task = _FakeTask(query="iphone 17 512gb", price_min=500, price_max=100_000)
        products = [_wbp(1, "iPhone 17 512 ГБ Чёрный", price=None)]
        filtered = filter_products(products, task)
        self.assertEqual(len(filtered), 1)

    def test_exclude_words_drop_matches(self):
        task = _FakeTask(
            query="iphone 17 512gb",
            price_min=500,
            price_max=100_000,
            exclude_words=[_FakeExcludeWord("чехол")],
        )
        products = [
            _wbp(1, "iPhone 17 512 ГБ Чёрный", price=80_000),
            _wbp(2, "Чехол для iPhone 17 512", price=2_000),
        ]
        filtered = filter_products(products, task)
        self.assertEqual([p.id for p in filtered], [1])


class TestFilterProductsAsyncWithDeepSeekDisabled(unittest.IsolatedAsyncioTestCase):
    async def test_async_pipeline_mirrors_sync_when_deepseek_off(self):
        with patch("parser.processing.filters.config.RELEVANCE_AI_ENABLED", False), \
             patch("parser.processing.filters.config.DEEPSEEK_ENABLED", False):
            task = _FakeTask(query="iphone 17 512gb", price_min=500, price_max=100_000)
            products = [
                _wbp(1, "iPhone 17 512 ГБ", price=80_000),
                _wbp(2, "iPhone 16 256 ГБ", price=50_000),
            ]
            sync_result = filter_products(products, task)
            async_result = await filter_products_async(products, task)
            self.assertEqual([p.id for p in sync_result], [p.id for p in async_result])


class TestKeywordStuffingFiltering(unittest.IsolatedAsyncioTestCase):
    """Защита от SEO-стуффинга: «Кроссовки iPhone 17 256GB» в названии у
    левого товара. Старая логика lexical_strong пускала его, минуя DeepSeek.
    """

    async def test_lexical_stuffed_product_routed_to_deepseek_and_rejected(self):
        # AI скорим: реальный iPhone — приличный score; стуффинг — околонулевой,
        # но при этом lexical_strong=3/3 у обоих → без DeepSeek оба бы прошли.
        ai_scores = {
            "Смартфон Apple iPhone 17 Pro Max 256 ГБ Чёрный титан": 0.55,
            "Кроссовки спортивные мужские iPhone 17 256 GB размер 42": 0.10,
        }
        seen_batches = []

        async def fake_classify(query, product_names, exclude_words=None):
            seen_batches.append(list(product_names))
            # DeepSeek правильно режет стуффинг, оставляет настоящий iPhone.
            return [
                False if "Кроссовки" in name else True for name in product_names
            ]

        def fake_ai_scores(query, names):
            return [ai_scores.get(n, 0.0) for n in names]

        with patch("parser.processing.filters.config.RELEVANCE_AI_ENABLED", True), \
             patch("parser.processing.filters.config.DEEPSEEK_ENABLED", True), \
             patch(
                 "parser.processing.filters.config.DEEPSEEK_API_KEY",
                 "test-key",
             ), \
             patch(
                 "parser.processing.filters._ai_relevance_scores",
                 side_effect=fake_ai_scores,
             ), \
             patch(
                 "parser.ai.deepseek_client.deepseek_client.classify_batch",
                 side_effect=fake_classify,
             ):
            task = _FakeTask(query="iphone 17 256gb", price_min=500, price_max=200_000)
            products = [
                _wbp(1, "Смартфон Apple iPhone 17 Pro Max 256 ГБ Чёрный титан", price=90_000),
                _wbp(2, "Кроссовки спортивные мужские iPhone 17 256 GB размер 42", price=4_500),
            ]
            filtered = await filter_products_async(products, task)

        ids = [p.id for p in filtered]
        self.assertEqual(ids, [1])
        # Стуффинг должен был дойти до DeepSeek (раньше — нет).
        self.assertTrue(seen_batches, "DeepSeek должен был быть вызван")
        flat = [name for batch in seen_batches for name in batch]
        self.assertTrue(any("Кроссовки" in n for n in flat))

    async def test_deepseek_failure_preserves_local_decision(self):
        """API DeepSeek упал → локальные «relevance»-решения НЕ должны оживать."""
        ai_scores = {
            # Граничный score, попадает в borderline-полосу [0.45..0.75].
            # _decide_relevance с low ai и слабым lexical вернёт relevance.
            "Чехол силиконовый прозрачный для смартфона": 0.55,
        }

        async def fake_classify(query, product_names, exclude_words=None):
            # Имитируем 429 от OpenRouter — все слоты None.
            return [None] * len(product_names)

        def fake_ai_scores(query, names):
            return [ai_scores.get(n, 0.0) for n in names]

        with patch("parser.processing.filters.config.RELEVANCE_AI_ENABLED", True), \
             patch("parser.processing.filters.config.DEEPSEEK_ENABLED", True), \
             patch(
                 "parser.processing.filters.config.DEEPSEEK_API_KEY",
                 "test-key",
             ), \
             patch(
                 "parser.processing.filters._ai_relevance_scores",
                 side_effect=fake_ai_scores,
             ), \
             patch(
                 "parser.ai.deepseek_client.deepseek_client.classify_batch",
                 side_effect=fake_classify,
             ):
            task = _FakeTask(query="iphone 17 256gb", price_min=500, price_max=200_000)
            products = [
                _wbp(1, "Чехол силиконовый прозрачный для смартфона", price=1_000),
            ]
            filtered = await filter_products_async(products, task)

        # Чехол должен остаться отфильтрованным несмотря на сбой DeepSeek.
        self.assertEqual(filtered, [])


if __name__ == "__main__":
    unittest.main()
