"""Tests for the DeepSeek/OpenRouter relevance classifier."""
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from parser.ai.deepseek_client import DeepSeekClient, _LRUCache, _cache_key


class _FakeResp:
    def __init__(self, status_code: int, payload: dict, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.text = text or json.dumps(payload)

    def json(self):
        return self._payload


def _ok_payload(results):
    content = json.dumps({"results": [{"i": i, "match": m} for i, m in results]})
    return {"choices": [{"message": {"content": content}}]}


class TestLRUCache(unittest.TestCase):
    def test_evicts_oldest(self):
        c = _LRUCache(max_size=2)
        c.set("a", True)
        c.set("b", False)
        c.set("c", True)
        self.assertIsNone(c.get("a"))
        self.assertFalse(c.get("b"))
        self.assertTrue(c.get("c"))

    def test_access_promotes_to_recent(self):
        c = _LRUCache(max_size=2)
        c.set("a", True)
        c.set("b", False)
        # Touch "a" → "b" becomes LRU
        self.assertTrue(c.get("a"))
        c.set("c", True)
        self.assertIsNone(c.get("b"))
        self.assertTrue(c.get("a"))


class TestCacheKeyStability(unittest.TestCase):
    def test_whitespace_and_case_normalized(self):
        k1 = _cache_key("iPhone 17", ["CASE"], "iPhone 17  512GB")
        k2 = _cache_key("iphone  17", ["case"], "iphone 17 512gb")
        self.assertEqual(k1, k2)

    def test_exclude_order_does_not_matter(self):
        k1 = _cache_key("q", ["a", "b"], "n")
        k2 = _cache_key("q", ["b", "a"], "n")
        self.assertEqual(k1, k2)


class TestClassifyBatch(unittest.IsolatedAsyncioTestCase):
    async def test_returns_per_product_decisions(self):
        client = DeepSeekClient()
        payload = _ok_payload([(1, True), (2, False), (3, True)])

        async def fake_post(self, url, json=None, headers=None):
            return _FakeResp(200, payload)

        with patch("parser.ai.deepseek_client.config.DEEPSEEK_API_KEY", "test-key"), \
             patch.object(httpx.AsyncClient, "post", new=fake_post):
            result = await client.classify_batch(
                query="iphone 17 512gb",
                product_names=["iPhone 17 512GB", "Чехол iPhone", "iPhone 17 512 ГБ Белый"],
                exclude_words=["чехол"],
            )
        self.assertEqual(result, [True, False, True])

    async def test_cache_hits_skip_network(self):
        client = DeepSeekClient()
        call_count = {"n": 0}

        async def fake_post(self, url, json=None, headers=None):
            call_count["n"] += 1
            # Only returns one result at a time in this test
            return _FakeResp(200, _ok_payload([(1, True)]))

        with patch("parser.ai.deepseek_client.config.DEEPSEEK_API_KEY", "test-key"), \
             patch.object(httpx.AsyncClient, "post", new=fake_post):
            r1 = await client.classify_batch("q", ["iPhone 17 512GB"], [])
            r2 = await client.classify_batch("q", ["iPhone 17 512GB"], [])

        self.assertEqual(r1, [True])
        self.assertEqual(r2, [True])
        self.assertEqual(call_count["n"], 1, "second call must hit cache")

    async def test_http_error_returns_none_per_item(self):
        """Failure must surface as None so caller falls back to local decision.

        Earlier this test asserted [True, True] — но это и был баг: при 429/5xx
        от OpenRouter все borderline-товары, отвергнутые локальной логикой,
        молча превращались в "match" и улетали пользователю как мусор.
        """
        client = DeepSeekClient()

        async def fake_post(self, url, json=None, headers=None):
            return _FakeResp(500, {"error": "upstream"}, text="boom")

        with patch("parser.ai.deepseek_client.config.DEEPSEEK_API_KEY", "test-key"), \
             patch.object(httpx.AsyncClient, "post", new=fake_post):
            result = await client.classify_batch("q", ["A", "B"], [])
        self.assertEqual(result, [None, None])

    async def test_no_api_key_returns_none(self):
        client = DeepSeekClient()
        with patch("parser.ai.deepseek_client.config.DEEPSEEK_API_KEY", None):
            result = await client.classify_batch("q", ["A"], [])
        self.assertEqual(result, [None])

    async def test_batches_respect_batch_size(self):
        client = DeepSeekClient()
        seen_batch_sizes = []

        async def fake_post(self, url, json=None, headers=None):
            # Count products in the user prompt
            user_msg = json["messages"][1]["content"]
            # lines starting with "<int>. " are products
            count = sum(1 for line in user_msg.splitlines() if line[:1].isdigit() and ". " in line[:5])
            seen_batch_sizes.append(count)
            results = [(i, True) for i in range(1, count + 1)]
            return _FakeResp(200, _ok_payload(results))

        with patch("parser.ai.deepseek_client.config.DEEPSEEK_API_KEY", "test-key"), \
             patch("parser.ai.deepseek_client.config.DEEPSEEK_BATCH_SIZE", 3), \
             patch.object(httpx.AsyncClient, "post", new=fake_post):
            names = [f"Product {i}" for i in range(7)]
            result = await client.classify_batch("q", names, [])

        self.assertEqual(len(result), 7)
        self.assertTrue(all(result))
        self.assertEqual(seen_batch_sizes, [3, 3, 1])

    async def test_partial_failure_only_failed_batch_returns_none(self):
        """If one batch fails and another succeeds, only the failed slots are None."""
        client = DeepSeekClient()
        call_count = {"n": 0}

        async def fake_post(self, url, json=None, headers=None):
            call_count["n"] += 1
            if call_count["n"] == 1:
                # First batch — succeed with all True
                return _FakeResp(200, _ok_payload([(1, True), (2, True), (3, True)]))
            # Second batch — boom
            return _FakeResp(500, {"error": "rate-limit"}, text="429-ish")

        with patch("parser.ai.deepseek_client.config.DEEPSEEK_API_KEY", "test-key"), \
             patch("parser.ai.deepseek_client.config.DEEPSEEK_BATCH_SIZE", 3), \
             patch.object(httpx.AsyncClient, "post", new=fake_post):
            result = await client.classify_batch(
                "q", [f"Product {i}" for i in range(5)], []
            )
        self.assertEqual(result, [True, True, True, None, None])


if __name__ == "__main__":
    unittest.main()
