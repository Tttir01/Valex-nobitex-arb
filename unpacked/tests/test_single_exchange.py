import unittest

from live.single_exchange import find_toman_triangles, _split_market


class SingleExchangeTriangleTests(unittest.TestCase):
    def test_split_market_uses_longest_quote_suffix(self):
        self.assertEqual(_split_market("BTCUSDT"), ("BTC", "USDT"))
        self.assertEqual(_split_market("BTC TMN".replace(" ", "")), ("BTC", "TMN"))

    def test_finds_profitable_three_market_toman_cycle(self):
        # TMN -> USDT (buy USDT), USDT -> BTC (buy BTC),
        # BTC -> TMN (sell BTC). Prices are intentionally profitable.
        books = {
            "USDTTMN": {
                "bids": [["99", "1000"]], "asks": [["100", "1000"]]
            },
            "BTCUSDT": {
                "bids": [["10", "100"]], "asks": [["10", "100"]]
            },
            "BTCTMN": {
                "bids": [["1100", "100"]], "asks": [["1110", "100"]]
            },
        }
        found = find_toman_triangles(
            "wallex", books, 1000, fee_buy=0, fee_sell=0,
            min_profit_pct=0.1
        )
        self.assertTrue(found)
        self.assertEqual(found[0].path, ("TMN", "USDT", "BTC", "TMN"))
        self.assertAlmostEqual(found[0].final_toman, 1100.0)
        self.assertAlmostEqual(found[0].net_profit_toman, 100.0)

    def test_rejects_cycle_when_top_level_quantity_is_insufficient(self):
        books = {
            "USDTTMN": {"bids": [["99", "1"]], "asks": [["100", "1"]]},
            "BTCUSDT": {"bids": [["10", "100"]], "asks": [["10", "100"]]},
            "BTCTMN": {"bids": [["1100", "100"]], "asks": [["1110", "100"]]},
        }
        self.assertEqual(find_toman_triangles(
            "wallex", books, 1000, fee_buy=0, fee_sell=0,
            min_profit_pct=0.1
        ), [])

    def test_fees_can_remove_apparent_profit(self):
        books = {
            "USDTTMN": {"bids": [["99", "1000"]], "asks": [["100", "1000"]]},
            "BTCUSDT": {"bids": [["10", "100"]], "asks": [["10", "100"]]},
            "BTCTMN": {"bids": [["1010", "100"]], "asks": [["1011", "100"]]},
        }
        self.assertEqual(find_toman_triangles(
            "wallex", books, 1000, fee_buy=0.01, fee_sell=0.01,
            min_profit_pct=0.1
        ), [])


if __name__ == "__main__":
    unittest.main()
