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
    def test_http_200_cache_miss_or_unknown_is_accepted_and_unwrapped(self):
        book = {
            "bid": [{"price": "99", "quantity": "2"}],
            "ask": [{"price": "101", "quantity": "3"}],
        }
        rows = {
            "BTCUSDT": {"meta": {"response_status": 200, "cache_status": "MISS"},
                        "payload": {"success": True, "result": book}},
            "ETHUSDT": {"meta": {"response_status": 200, "cache_status": None},
                        "payload": {"success": True, "result": book}},
            "XRPUSDT": {"meta": {"response_status": 200, "cache_status": "HIT"}},
            "SOLUSDT": {"meta": {"response_status": 503, "cache_status": "MISS"}},
            "DOGEUSDT": {"meta": {"response_status": 200, "cache_status": "MISS"},
                         "payload": {"success": False, "result": {}}},
        }
        books = _wallex_individual_fallback_books(FakeWallex(rows))
        self.assertEqual(set(books), {"BTCUSDT", "ETHUSDT"})
        self.assertEqual(books["BTCUSDT"], book)
        self.assertEqual(books["ETHUSDT"], book)

    def test_all_unverified_books_fail_closed(self):
        rows = {
            "BTCUSDT": {"meta": {"response_status": 200, "cache_status": "HIT"}},
            "ETHUSDT": {"meta": {"response_status": 503, "cache_status": None}},
            "XRPUSDT": {"meta": {"response_status": 200, "cache_status": "MISS"},
                        "error": True},
        }
        with self.assertRaisesRegex(RuntimeError, "no verified non-cache-HIT books"):
            _wallex_individual_fallback_books(FakeWallex(rows))

    def test_empty_market_catalogue_fails_closed(self):
        class EmptyWallex:
            def get_markets(self):
                return []
        with self.assertRaisesRegex(RuntimeError, "catalogue is empty"):
            _wallex_individual_fallback_books(EmptyWallex())


if __name__ == "__main__":
    unittest.main()
