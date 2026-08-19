"""Tests for proxy parsing — особенно формат host:port:user:pass из CSV-выгрузок
прокси-провайдеров. Раньше такие строки тихо отбрасывались и пул запускался
"без прокси", из-за чего VPS быстро получал 429 от WB."""
import unittest

from infrastructure.http.proxy_pool import ProxyPool


def _parse(s: str):
    pool = ProxyPool([])
    return pool._parse_proxy(s)


class TestProxyParsing(unittest.TestCase):
    def test_full_url_with_creds(self):
        proxy = _parse("http://user:pass@1.2.3.4:8080")
        self.assertIsNotNone(proxy)
        self.assertEqual(proxy.url, "http://1.2.3.4:8080")
        self.assertEqual(proxy.username, "user")
        self.assertEqual(proxy.password, "pass")

    def test_bare_host_port(self):
        proxy = _parse("1.2.3.4:8080")
        self.assertIsNotNone(proxy)
        self.assertEqual(proxy.url, "http://1.2.3.4:8080")
        self.assertIsNone(proxy.username)

    def test_provider_csv_format_host_port_user_pass(self):
        # Это формат, в котором Артур прислал список прокси.
        proxy = _parse("195.216.132.142:8000:mz1oSV:bquxrs")
        self.assertIsNotNone(proxy)
        self.assertEqual(proxy.url, "http://195.216.132.142:8000")
        self.assertEqual(proxy.username, "mz1oSV")
        self.assertEqual(proxy.password, "bquxrs")
        self.assertEqual(
            proxy.to_httpx_proxy(),
            "http://mz1oSV:bquxrs@195.216.132.142:8000",
        )

    def test_socks5_with_creds(self):
        proxy = _parse("socks5://u:p@10.0.0.1:1080")
        self.assertIsNotNone(proxy)
        self.assertEqual(proxy.url, "socks5://10.0.0.1:1080")
        self.assertEqual(proxy.to_httpx_proxy(), "socks5://u:p@10.0.0.1:1080")

    def test_invalid_returns_none(self):
        self.assertIsNone(_parse(""))
        self.assertIsNone(_parse("   "))
        # missing port — urlsplit can't recover
        self.assertIsNone(_parse("just-a-string"))


class TestProxyPoolBootstrap(unittest.TestCase):
    def test_pool_loads_provider_csv_lines(self):
        proxies_raw = [
            "195.216.132.142:8000:mz1oSV:bquxrs",
            "195.216.133.67:8000:mz1oSV:bquxrs",
            "http://existing:fmt@1.2.3.4:8080",
        ]
        pool = ProxyPool(proxies_raw)
        self.assertEqual(len(pool.proxies), 3)
        # Все credentials извлеклись
        self.assertTrue(all(p.username and p.password for p in pool.proxies))


if __name__ == "__main__":
    unittest.main()
