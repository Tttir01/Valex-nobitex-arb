import unittest

from types import SimpleNamespace

from live.single_exchange import find_toman_triangles, _split_market, _convert
from live.single_exchange_scan import (
    _nobitex_fallback_symbols, _stale_triangle_report_lines, _split_report_message,
)


class SingleExchangeTriangleTests(unittest.TestCase):
    def test_nobitex_fallback_uses_only_its_own_active_market_catalogue(self):
        class Client:
            def get_markets(self):
                return ["BTCUSDT", "USDTTMN", "BTCUSDT", ""]

        self.assertEqual(
            _nobitex_fallback_symbols(Client()), ["BTCUSDT", "USDTTMN"]
        )

    def test_nobitex_fallback_rejects_empty_market_catalogue(self):
        class Client:
            def get_markets(self):
                return []

        with self.assertRaisesRegex(RuntimeError, "catalogue is empty"):
            _nobitex_fallback_symbols(Client())

    def test_nobitex_fallback_rejects_invalid_market_catalogue(self):
        class Client:
            def get_markets(self):
                return None

        with self.assertRaisesRegex(RuntimeError, "catalogue is invalid"):
            _nobitex_fallback_symbols(Client())

    def test_split_market_uses_longest_quote_suffix(self):
        self.assertEqual(_split_market("BTCUSDT"), ("BTC", "USDT"))
        self.assertEqual(_split_market("BTCTMN"), ("BTC", "TMN"))
        self.assertEqual(_split_market("BTCIRT"), ("BTC", "TMN"))

    def test_normalizes_lowercase_market_keys_before_book_lookup(self):
        books = {
            "usdttmn": {"bids": [["99", "1000"]], "asks": [["100", "1000"]]},
            "btcusdt": {"bids": [["10", "100"]], "asks": [["10.1", "100"]]},
            "btctmn": {"bids": [["1100", "100"]], "asks": [["1110", "100"]]},
        }
        found = find_toman_triangles(
            "wallex", books, 1000, fee_buy=0, fee_sell=0,
            slippage_bps=0, min_profit_pct=0.1
        )
        self.assertTrue(found)
        self.assertEqual(found[0].markets, ("USDTTMN", "BTCUSDT", "BTCTMN"))

    def test_finds_profitable_three_market_toman_cycle(self):
        books = {
            "USDTTMN": {"bids": [["99", "1000"]], "asks": [["100", "1000"]]},
            "BTCUSDT": {"bids": [["10", "100"]], "asks": [["10.1", "100"]]},
            "BTCTMN": {"bids": [["1100", "100"]], "asks": [["1110", "100"]]},
        }
        found = find_toman_triangles(
            "wallex", books, 1000, fee_buy=0, fee_sell=0,
            slippage_bps=0, min_profit_pct=0.1
        )
        self.assertTrue(found)
        self.assertEqual(found[0].path, ("TMN", "USDT", "BTC", "TMN"))
        self.assertAlmostEqual(found[0].final_toman, 1089.1089108910892)
        self.assertAlmostEqual(found[0].net_profit_toman, 89.1089108910892)

    def test_nobitex_triangle_uses_quote_market_specific_taker_fees(self):
        books = {
            "USDTTMN": {"bids": [["99", "1000"]], "asks": [["100", "1000"]]},
            "BTCUSDT": {"bids": [["10", "100"]], "asks": [["10.1", "100"]]},
            "BTCTMN": {"bids": [["1100", "100"]], "asks": [["1110", "100"]]},
        }
        found = find_toman_triangles(
            "nobitex", books, 1000, fee_buy=0.0025, fee_sell=0.0025,
            slippage_bps=0, min_profit_pct=0.1,
            fee_schedule={"TMN": (0.0025, 0.0025), "USDT": (0.0013, 0.0013)}
        )
        self.assertTrue(found)
        self.assertAlmostEqual(found[0].final_toman, 1082.2614020420797)
        self.assertAlmostEqual(found[0].net_profit_pct, 8.226140204207976)

    def test_out_of_range_market_specific_fee_rates_fail_closed(self):
        book = {"bids": [["99", "1000"]], "asks": [["100", "1000"]]}
        invalid_rates = [
            (-0.001, 0.0025),
            (0.0025, -0.001),
            (1.0, 0.0025),
            (0.0025, 1.0),
            (float("inf"), 0.0025),
            (0.0025, float("-inf")),
        ]
        for rates in invalid_rates:
            with self.subTest(rates=rates):
                result = _convert(
                    100, "TMN", "USDT", "USDTTMN", book,
                    0.0025, 0.0025, 0,
                    fee_schedule={"TMN": rates},
                )
                self.assertIsNone(result)

    def test_unknown_quote_asset_fee_tier_fails_closed(self):
        book = {"bids": [["99", "1000"]], "asks": [["100", "1000"]]}
        result = _convert(
            100, "BTC", "ETH", "ETHBTC", book,
            0.0025, 0.0025, 0,
            fee_schedule={"TMN": (0.0025, 0.0025), "USDT": (0.0013, 0.0013)},
        )
        self.assertIsNone(result)

    def test_non_finite_market_specific_fee_schedule_fails_closed(self):
        book = {"bids": [["99", "1000"]], "asks": [["100", "1000"]]}
        result = _convert(
            100, "TMN", "USDT", "USDTTMN", book,
            0.0025, 0.0025, 0,
            fee_schedule={"TMN": (float("nan"), 0.0025)},
        )
        self.assertIsNone(result)

    def test_finds_reverse_direction_for_second_and_third_legs(self):
        books = {
            "BTCTMN": {"bids": [["1020", "2"]], "asks": [["1030", "2"]]},
            "BTCUSDT": {"bids": [["2", "2"]], "asks": [["2.01", "2"]]},
            "USDTTMN": {"bids": [["600", "10"]], "asks": [["610", "10"]]},
        }
        found = find_toman_triangles(
            "wallex", books, 1000, fee_buy=0, fee_sell=0,
            slippage_bps=0, min_profit_pct=0.1
        )
        self.assertTrue(found)
        self.assertEqual(found[0].path, ("TMN", "BTC", "USDT", "TMN"))
        self.assertAlmostEqual(found[0].final_toman, 1000 / 1030 * 2 * 600)

    def test_rejects_cycle_when_top_level_quantity_is_insufficient(self):
        books = {
            "USDTTMN": {"bids": [["99", "1"]], "asks": [["100", "1"]]},
            "BTCUSDT": {"bids": [["10", "100"]], "asks": [["10.1", "100"]]},
            "BTCTMN": {"bids": [["1100", "100"]], "asks": [["1110", "100"]]},
        }
        self.assertEqual(find_toman_triangles(
            "wallex", books, 1000, fee_buy=0, fee_sell=0,
            slippage_bps=0, min_profit_pct=0.1
        ), [])


    def test_rejects_triangle_with_implausibly_wide_leg(self):
        books = {
            "USDTTMN": {"bids": [["99", "1000"]], "asks": [["100", "1000"]]},
            "BTCUSDT": {"bids": [["10", "100"]], "asks": [["10.3", "100"]]},
            "BTCTMN": {"bids": [["1100", "100"]], "asks": [["1110", "100"]]},
        }
        self.assertEqual(find_toman_triangles(
            "wallex", books, 1000, fee_buy=0, fee_sell=0,
            slippage_bps=0, min_profit_pct=0.1
        ), [])

    def test_fees_and_slippage_can_remove_apparent_profit(self):
        books = {
            "USDTTMN": {"bids": [["99", "1000"]], "asks": [["100", "1000"]]},
            "BTCUSDT": {"bids": [["10", "100"]], "asks": [["10.1", "100"]]},
            "BTCTMN": {"bids": [["1010", "100"]], "asks": [["1011", "100"]]},
        }
        self.assertEqual(find_toman_triangles(
            "wallex", books, 1000, fee_buy=0.01, fee_sell=0.01,
            slippage_bps=20, min_profit_pct=0.1
        ), [])


    def test_buy_conversion_consumes_multiple_ask_levels(self):
        book = {
            "asks": [["101", "10"], ["100", "5"]],
            "bids": [["99", "20"]],
        }
        # 600 quote buys 5 at 100 and 0.990099 at 101.
        result = _convert(600, "TMN", "USD", "USDTMN", book, 0, 0, 0)
        self.assertAlmostEqual(result, 5 + 100 / 101)

    def test_sell_conversion_consumes_multiple_bid_levels(self):
        book = {
            "asks": [["102", "20"]],
            "bids": [["99", "5"], ["100", "2"]],
        }
        # Selling 4 units consumes 2 at 100 and 2 at 99.
        result = _convert(4, "BTC", "USDT", "BTCUSDT", book, 0, 0, 0)
        self.assertAlmostEqual(result, 398)

    def test_multi_level_conversion_rejects_insufficient_total_depth(self):
        book = {
            "asks": [["100", "2"], ["101", "2"]],
            "bids": [["99", "2"], ["98", "1"]],
        }
        self.assertIsNone(_convert(500, "TMN", "USD", "USDTMN", book, 0, 0, 0))
        self.assertIsNone(_convert(4, "BTC", "USDT", "BTCUSDT", book, 0, 0, 0))

    def test_non_finite_depth_levels_are_ignored(self):
        book = {
            "asks": [["100", "5"], ["inf", "100"]],
            "bids": [["99", "5"], ["98", "inf"]],
        }
        self.assertIsNone(_convert(600, "TMN", "USD", "USDTMN", book, 0, 0, 0))
        self.assertIsNone(_convert(6, "BTC", "USDT", "BTCUSDT", book, 0, 0, 0))

    def test_invalid_fee_or_slippage_inputs_fail_closed(self):
        book = {"asks": [["100", "10"]], "bids": [["99", "10"]]}
        self.assertIsNone(_convert(100, "TMN", "USD", "USDTMN", book, -0.01, 0, 0))
        self.assertIsNone(_convert(100, "TMN", "USD", "USDTMN", book, 0, 0, float("nan")))
        self.assertIsNone(_convert(100, "TMN", "USD", "USDTMN", book, 1, 0, 0))



    def test_stale_triangle_diagnostics_include_profit_and_rejection_reason(self):
        triangle = SimpleNamespace(
            path=("TMN", "USDT", "BTC", "TMN"),
            markets=("USDTTMN", "BTCUSDT", "BTCTMN"),
            net_profit_toman=8965.68,
            net_profit_pct=2.5616,
        )
        lines = _stale_triangle_report_lines(
            "wallex", [(triangle, "BTCUSDT:age_seconds=12286.4")]
        )
        self.assertEqual(len(lines), 1)
        self.assertIn("WALLEX", lines[0])
        self.assertIn("8,966 تومان", lines[0])
        self.assertIn("2.562٪", lines[0])
        self.assertIn("BTCUSDT:age_seconds=12286.4", lines[0])
        self.assertIn("غیرقابل معامله", lines[0])
        self.assertIn("پیش از رد تازگی", lines[0])

    def test_stale_triangle_report_keeps_every_rejection_across_parts(self):
        triangles = [
            (SimpleNamespace(
                path=("TMN", "USDT", f"COIN{i}", "TMN"),
                markets=("USDTTMN", f"COIN{i}USDT", f"COIN{i}TMN"),
                net_profit_toman=9000 + i,
                net_profit_pct=2.5 + i / 100,
            ), f"COIN{i}USDT:age_seconds=500")
            for i in range(120)
        ]
        lines = _stale_triangle_report_lines("wallex", triangles)
        parts = _split_report_message("\n".join(lines), limit=900)
        self.assertGreater(len(parts), 1)
        combined = "\n".join(parts)
        for i in range(120):
            self.assertIn(f"COIN{i}USDT", combined)
        self.assertIn("غیرقابل معامله", combined)

if __name__ == "__main__":
    unittest.main()
