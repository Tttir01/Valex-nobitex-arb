import unittest

from live.single_exchange_scan import _wallex_individual_fallback_books


class FakeWallex:
    def __init__(self, rows):
        self.rows = rows
        self.last_single_depth_meta = {}

    def get_markets(self):
        return list(self.rows)

    def get_depth(self, symbol):
        row = self.rows[symbol]
        self.last_single_depth_meta = dict(row["meta"])
        if row.get("error"):
            raise RuntimeError("simulated request failure")
        return row.get("payload", {
            "success": True,
            "result": {
                "bid": [{"price": "99", "quantity": "2"}],
                "ask": [{"price": "101", "quantity": "3"}],
            },
        })


class WallexIndividualFallbackTests(unittest.TestCase):
    def test_only_http_200_explicit_cache_miss_books_are_accepted(self):
        good = {"response_status": 200, "cache_status": "MISS"}
        rows = {
            "BTCUSDT": {"meta": good},
            "ETHUSDT": {"meta": {"response_status": 200, "cache_status": "HIT"}},
            "XRPUSDT": {"meta": {"response_status": 200, "cache_status": None}},
            "SOLUSDT": {"meta": {"response_status": 503, "cache_status": "MISS"}},
            "DOGEUSDT": {"meta": good, "payload": {"success": False, "result": {}}},
        }
        books = _wallex_individual_fallback_books(FakeWallex(rows))
        self.assertEqual(set(books), {"BTCUSDT"})

    def test_all_unverified_books_fail_closed(self):
        rows = {
            "BTCUSDT": {"meta": {"response_status": 200, "cache_status": "HIT"}},
            "ETHUSDT": {"meta": {"response_status": 200, "cache_status": None}},
        }
        with self.assertRaisesRegex(RuntimeError, "no verified cache-MISS books"):
            _wallex_individual_fallback_books(FakeWallex(rows))

    def test_empty_market_catalogue_fails_closed(self):
        class EmptyWallex:
            def get_markets(self):
                return []
        with self.assertRaisesRegex(RuntimeError, "catalogue is empty"):
            _wallex_individual_fallback_books(EmptyWallex())


if __name__ == "__main__":
    unittest.main()
