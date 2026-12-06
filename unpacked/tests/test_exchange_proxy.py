"""Tests for the optional authenticated exchange egress proxy."""
import unittest
from unittest.mock import patch, MagicMock

from live import exchanges


class ExchangeProxyTests(unittest.TestCase):
    def test_proxy_url_requires_http_auth_and_port(self):
        with patch.dict("os.environ", {
            "EXCHANGE_HTTPS_PROXY": "http://proxyuser:proxypass@10.66.0.1:8888",
        }):
            config = exchanges._exchange_proxy_config()
        self.assertEqual(config["host"], "10.66.0.1")
        self.assertEqual(config["port"], 8888)
        self.assertEqual(config["auth"], ("proxyuser", "proxypass"))

    def test_proxy_missing_auth_fails_closed(self):
        with patch.dict("os.environ", {
            "EXCHANGE_HTTPS_PROXY": "http://10.66.0.1:8888",
        }):
            with self.assertRaisesRegex(RuntimeError, "requires both"):
                exchanges._exchange_proxy_config()

    def test_proxy_rejects_non_http_scheme(self):
        with patch.dict("os.environ", {
            "EXCHANGE_HTTPS_PROXY": "socks5://user:pass@10.66.0.1:1080",
        }):
            with self.assertRaisesRegex(RuntimeError, "http://"):
                exchanges._exchange_proxy_config()

    def test_exchange_urlopen_uses_configured_connect_proxy(self):
        opener = MagicMock()
        expected = object()
        opener.open.return_value = expected
        with patch.dict("os.environ", {
            "EXCHANGE_HTTPS_PROXY": "http://proxyuser:proxypass@10.66.0.1:8888",
        }), patch.object(exchanges, "build_opener", return_value=opener) as build:
            result = exchanges.urlopen("https://api.wallex.ir/v2/depth/all", timeout=7)
        self.assertIs(result, expected)
        mapping = build.call_args.args[0].proxies
        self.assertEqual(mapping["https"], "http://proxyuser:proxypass@10.66.0.1:8888")
        opener.open.assert_called_once_with("https://api.wallex.ir/v2/depth/all", timeout=7)

    def test_exchange_urlopen_direct_when_proxy_not_configured(self):
        expected = object()
        with patch.dict("os.environ", {"EXCHANGE_HTTPS_PROXY": ""}), patch.object(
            exchanges, "_stdlib_urlopen", return_value=expected
        ) as direct:
            result = exchanges.urlopen("https://api.wallex.ir/v2/depth/all", timeout=4)
        self.assertIs(result, expected)
        direct.assert_called_once_with("https://api.wallex.ir/v2/depth/all", timeout=4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
