import unittest

from live.single_exchange import find_toman_triangles, _split_market


class SingleExchangeTriangleTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
