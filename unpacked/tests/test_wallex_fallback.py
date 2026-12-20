import unittest
from unittest.mock import patch

from live.single_exchange_scan import (
    _wallex_books_for_triangle_scan, _wallex_individual_fallback_books,
)
from live.cycle import _wallex_books_for_cross_exchange_scan


class FakeWallex:
    def __init__(self, rows, shared_calls=None):
        self.rows = rows
        self.last_single_depth_meta = {}
        self.last_depth_snapshot_meta = {"response_status": 200, "cache_status": "HIT"}
        self.depth_calls = shared_calls if shared_calls is not None else []
        self.bulk_book = {"bulk": True}

    def new_depth_client(self):
        return FakeWallex(self.rows, self.depth_calls)


    def get_markets(self):
        return list(self.rows)

    def get_all_depths(self):
        return {"BULK": self.bulk_book}

    def get_depth(self, symbol):
        self.depth_calls.append(symbol)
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
    def test_bulk_cache_hit_is_discarded_and_individual_books_are_used(self):
        book = {
            "bid": [{"price": "99", "quantity": "2"}],
            "ask": [{"price": "101", "quantity": "3"}],
        }
        client = FakeWallex({
            "BTCUSDT": {"meta": {"response_status": 200, "cache_status": "MISS"},
                        "payload": {"success": True, "result": book}},
        })
        with patch("live.single_exchange_scan.wallex_bulk_snapshot_is_eligible",
                   return_value=(False, "cache_hit")):
            books = _wallex_books_for_triangle_scan(client)
        self.assertEqual(books, {"BTCUSDT": book})
        self.assertNotIn("BULK", books)
        self.assertEqual(client.depth_calls, ["BTCUSDT"])
        self.assertEqual(client.last_triangle_book_source, "individual_fallback")

    def test_cross_exchange_uses_candidate_only_fallback_when_bulk_is_cached(self):
        book = {
            "bid": [{"price": "99", "quantity": "2"}],
            "ask": [{"price": "101", "quantity": "3"}],
        }
        rows = {
            "BTCUSDT": {"meta": {"response_status": 200, "cache_status": "MISS"},
                        "payload": {"success": True, "result": book}},
            "ETHUSDT": {"meta": {"response_status": 200, "cache_status": "MISS"},
                        "payload": {"success": True, "result": book}},
        }
        client = FakeWallex(rows)
        books, source = _wallex_books_for_cross_exchange_scan(client, ["BTCUSDT"])
        self.assertEqual(books, {"BTCUSDT": book})
        self.assertEqual(source, "individual_fallback_explicit_cache_miss")
        self.assertEqual(client.depth_calls, ["BTCUSDT"])

    def test_eligible_bulk_snapshot_is_used_without_individual_requests(self):
        client = FakeWallex({
            "BTCUSDT": {"meta": {"response_status": 200, "cache_status": "MISS"}},
        })
        with patch("live.single_exchange_scan.wallex_bulk_snapshot_is_eligible",
                   return_value=(True, "eligible_http_snapshot")):
            books = _wallex_books_for_triangle_scan(client)
        self.assertEqual(books, {"BULK": {"bulk": True}})
        self.assertEqual(client.depth_calls, [])
        self.assertEqual(client.last_triangle_book_source, "eligible_bulk")

    def test_rejected_bulk_snapshot_fails_closed_if_individual_fallback_fails(self):
        client = FakeWallex({
            "BTCUSDT": {"meta": {"response_status": 200, "cache_status": "HIT"}},
        })
        with patch("live.single_exchange_scan.wallex_bulk_snapshot_is_eligible",
                   return_value=(False, "cache_hit")):
            with self.assertRaisesRegex(RuntimeError, "no verified non-cache-HIT books"):
                _wallex_books_for_triangle_scan(client)

    def test_http_200_requires_explicit_cache_miss_and_unknown_is_rejected(self):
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
        self.assertEqual(set(books), {"BTCUSDT"})
        self.assertEqual(books["BTCUSDT"], book)
        summary = FakeWallex(rows)
        verified = _wallex_individual_fallback_books(summary)
        self.assertEqual(set(verified), {"BTCUSDT"})
        self.assertEqual(summary.last_triangle_book_meta["catalogue"], 5)
        self.assertEqual(summary.last_triangle_book_meta["accepted"], 1)
        self.assertEqual(summary.last_triangle_book_meta["rejected"], 4)
        self.assertEqual(summary.last_triangle_book_meta["cache_hits"], 1)
        self.assertEqual(summary.last_triangle_book_meta["http_errors"], 1)
        self.assertEqual(summary.last_triangle_book_meta["invalid_books"], 1)
        self.assertEqual(summary.last_triangle_book_meta["other_errors"], 1)
        self.assertEqual(summary.last_triangle_book_meta["rejection_reasons"]["cache_status_UNKNOWN"], 1)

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
