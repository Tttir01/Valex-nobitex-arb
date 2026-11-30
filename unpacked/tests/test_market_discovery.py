import unittest
from unittest.mock import Mock

from live.run_live import discover_common_symbols


class MarketDiscoveryTests(unittest.TestCase):
    def test_only_common_active_usdt_pairs_are_selected(self):
        wallex = Mock()
        nobitex = Mock()
        wallex.get_markets.return_value = [
            "BTCUSDT", "ETHUSDT", "XRPUSDT", "BTCIRT", "DOGEUSDT"
        ]
        nobitex.get_markets.return_value = [
            "BTCUSDT", "ETHUSDT", "SOLUSDT", "BTCIRT", "DOGEIRT"
        ]
        self.assertEqual(
            discover_common_symbols(wallex, nobitex),
            ["BTCUSDT", "ETHUSDT"],
        )

    def test_no_common_usdt_market_fails_closed(self):
        wallex = Mock()
        nobitex = Mock()
        wallex.get_markets.return_value = ["BTCUSDT"]
        nobitex.get_markets.return_value = ["ETHUSDT"]
        with self.assertRaisesRegex(RuntimeError, "No common open USDT or Toman markets"):
            discover_common_symbols(wallex, nobitex)

    def test_common_toman_markets_are_selected_with_usdt(self):
        wallex = Mock()
        nobitex = Mock()
        wallex.get_markets.return_value = ["BTCUSDT", "ETHTMN", "BTC TMN", "DOGEUSDT"]
        nobitex.get_markets.return_value = ["BTCUSDT", "ETHTMN", "SOLTMN", "DOGEUSDT"]
        self.assertEqual(
            discover_common_symbols(wallex, nobitex),
            ["BTCUSDT", "DOGEUSDT", "ETHTMN"],
        )

    def test_market_catalogue_error_propagates(self):
        wallex = Mock()
        nobitex = Mock()
        wallex.get_markets.side_effect = TimeoutError("market list timeout")
        with self.assertRaisesRegex(TimeoutError, "market list timeout"):
            discover_common_symbols(wallex, nobitex)


if __name__ == "__main__":
    unittest.main()
