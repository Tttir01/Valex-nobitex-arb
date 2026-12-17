import json
import time
import unittest
from unittest.mock import MagicMock, Mock, patch

from live.exchanges import NobitexClient
from live.run_live import discover_common_symbols, _paper_virtual_inventory_enabled


class VirtualInventorySafetyTests(unittest.TestCase):
    def test_virtual_inventory_is_disabled_by_default(self):
        with patch.dict("os.environ", {}, clear=True):
            with patch("live.run_live.PAPER_MODE", True), patch("live.run_live.ENABLE_LIVE_TRADING", False):
                self.assertFalse(_paper_virtual_inventory_enabled())

    def test_virtual_inventory_requires_explicit_opt_in_and_paper_mode(self):
        with patch.dict("os.environ", {"PAPER_VIRTUAL_INVENTORY": "true"}):
            with patch("live.run_live.PAPER_MODE", True), patch("live.run_live.ENABLE_LIVE_TRADING", False):
                self.assertTrue(_paper_virtual_inventory_enabled())

    def test_virtual_inventory_is_blocked_when_paper_mode_is_off(self):
        with patch.dict("os.environ", {"PAPER_VIRTUAL_INVENTORY": "true"}):
            with patch("live.run_live.PAPER_MODE", False), patch("live.run_live.ENABLE_LIVE_TRADING", False):
                self.assertFalse(_paper_virtual_inventory_enabled())

    def test_virtual_inventory_is_blocked_when_live_trading_flag_is_on(self):
        with patch.dict("os.environ", {"PAPER_VIRTUAL_INVENTORY": "true"}):
            with patch("live.run_live.PAPER_MODE", True), patch("live.run_live.ENABLE_LIVE_TRADING", True):
                self.assertFalse(_paper_virtual_inventory_enabled())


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


    def test_nobitex_individual_book_fallback_accepts_only_fresh_timestamped_books(self):
        now_ms = int(time.time() * 1000)
        client = NobitexClient()
        def fake_depth(symbol):
            if symbol == "OLDUSDT":
                stamp = now_ms - 181_000
            elif symbol == "MISSINGUSDT":
                stamp = None
            else:
                stamp = now_ms
            payload = {"status": "ok", "bids": [["10", "2"]], "asks": [["11", "3"]]}
            if stamp is not None:
                payload["lastUpdate"] = stamp
            return payload
        with patch.object(client, "get_depth", side_effect=fake_depth):
            books = client.get_depths(["BTCUSDT", "OLDUSDT", "MISSINGUSDT"])
        self.assertEqual(list(books), ["BTCUSDT"])
        self.assertIn("lastUpdate", books["BTCUSDT"])

    def test_nobitex_individual_book_fallback_fails_when_no_fresh_books(self):
        client = NobitexClient()
        with patch.object(client, "get_depth", return_value={
            "status": "ok", "lastUpdate": 1, "bids": [["10", "2"]], "asks": [["11", "3"]]
        }):
            with self.assertRaisesRegex(RuntimeError, "no fresh valid books"):
                client.get_depths(["BTCUSDT"])

    def test_nobitex_individual_book_fallback_logs_rejection_categories(self):
        now_ms = int(time.time() * 1000)
        client = NobitexClient()

        def fake_depth(symbol):
            if symbol == "DENIEDUSDT":
                raise RuntimeError("Nobitex public orderbook HTTP 403")
            if symbol == "EDGEUSDT":
                raise RuntimeError("Nobitex public orderbook HTTP 520")
            if symbol == "OLDUSDT":
                return {"status": "ok", "lastUpdate": now_ms - 181_000,
                        "bids": [["10", "2"]], "asks": [["11", "3"]]}
            if symbol == "EMPTYUSDT":
                return {"status": "ok", "lastUpdate": now_ms,
                        "bids": [], "asks": [["11", "3"]]}
            return {"status": "ok", "lastUpdate": now_ms,
                    "bids": [["10", "2"]], "asks": [["11", "3"]]}

        with patch.object(client, "get_depth", side_effect=fake_depth):
            with self.assertLogs("live.exchanges", level="WARNING") as captured:
                books = client.get_depths([
                    "BTCUSDT", "DENIEDUSDT", "EDGEUSDT", "OLDUSDT", "EMPTYUSDT"
                ])
        self.assertEqual(list(books), ["BTCUSDT"])
        message = "\\n".join(captured.output)
        self.assertIn("http_403:1", message)
        self.assertIn("http_520:1", message)
        self.assertNotIn("request_RuntimeError", message)
        self.assertIn("timestamp_stale:1", message)
        self.assertIn("bids_empty:1", message)

    def test_wallex_symbols_are_used_as_candidates_when_nobitex_catalogue_times_out(self):
        wallex = Mock()
        nobitex = Mock()
        wallex.get_markets.return_value = ["BTCUSDT", "ETHUSDT", "XRPUSDT"]
        nobitex.get_markets.side_effect = TimeoutError("Nobitex catalogue timeout")
        with patch("live.run_live.time.sleep"):
            self.assertEqual(
                discover_common_symbols(wallex, nobitex),
                ["BTCUSDT", "ETHUSDT", "XRPUSDT"],
            )
        self.assertEqual(nobitex.get_markets.call_count, 3)

    def test_nobitex_stats_timeout_falls_back_to_only_fresh_all_orderbooks(self):
        now_ms = int(time.time() * 1000)
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = json.dumps({
            "status": "ok",
            "BTCIRT": {"lastUpdate": now_ms, "bids": [["1", "2"]], "asks": [["2", "3"]]},
            "USDTIRT": {"lastUpdate": now_ms - 30_000, "bids": [["1", "2"]], "asks": [["2", "3"]]},
            "OLDIRT": {"lastUpdate": now_ms - 181_000, "bids": [["1", "2"]], "asks": [["2", "3"]]},
            "EMPTYIRT": {"lastUpdate": now_ms, "bids": [], "asks": [["2", "3"]]},
            "BTCUSDT": {"lastUpdate": now_ms, "bids": [["1", "2"]], "asks": [["2", "3"]]},
        }).encode()
        with patch("live.exchanges.urlopen", side_effect=[TimeoutError("stats timeout"), response]):
            markets = NobitexClient().get_markets()
        self.assertEqual(markets, ["BTCTMN", "BTCUSDT", "USDTTMN"])

    def test_usdt_toman_rate_uses_documented_bulk_endpoint_after_single_market_403(self):
        now_ms = int(time.time() * 1000)
        client = NobitexClient()
        with patch.object(client, "get_depth", side_effect=RuntimeError(
            "Nobitex public orderbook HTTP 403"
        )) as single, patch.object(client, "get_all_depths", return_value={
            "USDTTMN": {
                "status": "ok",
                "lastUpdate": now_ms,
                "bids": [["300000", "2"]],
                "asks": [["302000", "3"]],
            }
        }) as bulk:
            rate = client.get_usdt_toman_rate()
        self.assertEqual(rate, 30100.0)
        single.assert_called_once_with("USDTIRT")
        bulk.assert_called_once_with()

    def test_usdt_toman_rate_fails_closed_when_bulk_book_is_stale(self):
        stale_ms = int(time.time() * 1000) - 181_000
        client = NobitexClient()
        with patch.object(client, "get_depth", side_effect=RuntimeError(
            "Nobitex public orderbook HTTP 403"
        )), patch.object(client, "get_all_depths", return_value={
            "USDTTMN": {
                "status": "ok",
                "lastUpdate": stale_ms,
                "bids": [["300000", "2"]],
                "asks": [["302000", "3"]],
            }
        }):
            with self.assertRaisesRegex(RuntimeError, "stale"):
                client.get_usdt_toman_rate()

    def test_usdt_toman_rate_fails_closed_when_bulk_endpoint_fails(self):
        client = NobitexClient()
        with patch.object(client, "get_depth", side_effect=RuntimeError(
            "Nobitex public orderbook HTTP 403"
        )), patch.object(client, "get_all_depths", side_effect=RuntimeError(
            "Nobitex public bulk orderbook HTTP 403"
        )):
            with self.assertRaisesRegex(RuntimeError, "bulk orderbook fallback failed"):
                client.get_usdt_toman_rate()

    def test_market_catalogue_error_fails_after_three_attempts(self):
        wallex = Mock()
        nobitex = Mock()
        wallex.get_markets.side_effect = TimeoutError("market list timeout")
        with patch("live.run_live.time.sleep") as sleep:
            with self.assertRaisesRegex(
                RuntimeError,
                r"Wallex market discovery failed after 3 attempts; last_error=TimeoutError: market list timeout",
            ):
                discover_common_symbols(wallex, nobitex)
        self.assertEqual(wallex.get_markets.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_transient_market_catalogue_timeout_is_retried(self):
        wallex = Mock()
        nobitex = Mock()
        wallex.get_markets.side_effect = [
            TimeoutError("temporary timeout"),
            ["BTCUSDT", "ETHTMN"],
        ]
        nobitex.get_markets.return_value = ["BTCUSDT", "ETHTMN"]
        with patch("live.run_live.time.sleep"):
            self.assertEqual(
                discover_common_symbols(wallex, nobitex),
                ["BTCUSDT", "ETHTMN"],
            )
        self.assertEqual(wallex.get_markets.call_count, 2)


if __name__ == "__main__":
    unittest.main()
