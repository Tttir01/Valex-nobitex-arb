import unittest
from unittest.mock import patch

from live.single_exchange import Triangle, scan_exchange_triangles
from live.exchanges import WallexClient
from live.single_exchange_scan import (
    _filter_fresh_wallex_triangles, _fresh_nobitex, _scan_fresh_wallex_triangles
)


class FakeWallex:
    def __init__(self, stamps):
        self.stamps = stamps
        self.calls = []

    def get_latest_trade_timestamp(self, symbol):
        self.calls.append(symbol)
        value = self.stamps[symbol]
        if isinstance(value, Exception):
            raise value
        return value


def triangle(markets):
    return Triangle(
        exchange="wallex", path=("TMN", "USDT", "BTC", "TMN"),
        markets=tuple(markets), start_toman=1000, final_toman=1100,
        net_profit_toman=100, net_profit_pct=10,
    )


class WallexTriangleFreshnessTests(unittest.TestCase):
    @patch("live.single_exchange.find_toman_triangles")
    def test_scan_wrapper_accepts_expanded_result_limit(self, scan_mock):
        scan_mock.return_value = []
        scan_exchange_triangles("wallex", {}, 1000, max_results=5000)
        self.assertEqual(scan_mock.call_args.kwargs["max_results"], 5000)

    @patch("live.single_exchange_scan._filter_fresh_wallex_triangles")
    @patch("live.single_exchange_scan.scan_exchange_triangles")
    def test_expands_candidate_window_past_stale_first_5000(
        self, scan_mock, freshness_mock
    ):
        stale = [triangle((f"STALE{i}", "BTCUSDT", "BTCTMN")) for i in range(5000)]
        fresh = triangle(("USDTTMN", "BTCUSDT", "BTCTMN"))
        scan_mock.side_effect = [stale, stale + [fresh]]
        freshness_mock.side_effect = [
            ([], [(item, "stale") for item in stale]),
            ([fresh], []),
        ]

        found, candidate_count, stale_count = _scan_fresh_wallex_triangles(
            "wallex", {}, 1000, 0.001, 0.001, FakeWallex({}), target_count=1
        )

        self.assertEqual(found, [fresh])
        self.assertEqual(candidate_count, 5001)
        self.assertEqual(stale_count, 5000)
        self.assertEqual(
            [call.kwargs["max_results"] for call in scan_mock.call_args_list],
            [5000, 10000],
        )

    @patch("live.single_exchange_scan._filter_fresh_wallex_triangles")
    @patch("live.single_exchange_scan.scan_exchange_triangles")
    def test_expansion_stops_at_hard_candidate_cap(self, scan_mock, freshness_mock):
        candidates = [triangle((f"STALE{i}", "BTCUSDT", "BTCTMN")) for i in range(4)]
        scan_mock.side_effect = [candidates[:2], candidates]
        freshness_mock.side_effect = [
            ([], [(item, "stale") for item in candidates[:2]]),
            ([], [(item, "stale") for item in candidates[2:]]),
        ]

        found, candidate_count, stale_count = _scan_fresh_wallex_triangles(
            "wallex", {}, 1000, 0.001, 0.001, FakeWallex({}),
            target_count=1, initial_limit=2, max_limit=4
        )

        self.assertEqual(found, [])
        self.assertEqual(candidate_count, 4)
        self.assertEqual(stale_count, 4)
        self.assertEqual(
            [call.kwargs["max_results"] for call in scan_mock.call_args_list],
            [2, 4],
        )

    @patch("live.single_exchange_scan.time.time", return_value=1_700_000_100)
    def test_accepts_only_when_all_three_legs_are_fresh(self, _clock):
        client = FakeWallex({"USDTTMN": 1_700_000_090,
                             "BTCUSDT": 1_700_000_080,
                             "BTCTMN": 1_700_000_070})
        accepted, rejected = _filter_fresh_wallex_triangles(
            [triangle(("USDTTMN", "BTCUSDT", "BTCTMN"))], client)
        self.assertEqual(len(accepted), 1)
        self.assertEqual(rejected, [])
        self.assertEqual(len(client.calls), 3)

    @patch("live.single_exchange_scan.time.time", return_value=1_700_000_300)
    def test_rejects_triangle_if_any_leg_is_older_than_180_seconds(self, _clock):
        client = FakeWallex({"USDTTMN": 1_700_000_290,
                             "BTCUSDT": 1_700_000_100,
                             "BTCTMN": 1_700_000_290})
        accepted, rejected = _filter_fresh_wallex_triangles(
            [triangle(("USDTTMN", "BTCUSDT", "BTCTMN"))], client)
        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("age_seconds=200.0", rejected[0][1])

    @patch("live.single_exchange_scan.time.time", return_value=1_700_000_100)
    def test_fails_closed_when_trade_timestamp_is_unavailable(self, _clock):
        client = FakeWallex({"USDTTMN": 1_700_000_090,
                             "BTCUSDT": RuntimeError("unavailable"),
                             "BTCTMN": 1_700_000_090})
        accepted, rejected = _filter_fresh_wallex_triangles(
            [triangle(("USDTTMN", "BTCUSDT", "BTCTMN"))], client)
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0][1], "BTCUSDT:timestamp_unavailable")


    @patch("live.single_exchange_scan.time.time", return_value=1_700_000_100)
    def test_rejects_non_finite_wallex_timestamps(self, _clock):
        for invalid_stamp in (float("nan"), float("inf"), float("-inf")):
            client = FakeWallex({"USDTTMN": invalid_stamp,
                                 "BTCUSDT": 1_700_000_090,
                                 "BTCTMN": 1_700_000_090})
            accepted, rejected = _filter_fresh_wallex_triangles(
                [triangle(("USDTTMN", "BTCUSDT", "BTCTMN"))], client)
            self.assertEqual(accepted, [])
            self.assertEqual(rejected[0][1], "USDTTMN:invalid_timestamp")

    def test_rejects_non_finite_nobitex_book_timestamps(self):
        for invalid_stamp in (float("nan"), float("inf"), float("-inf")):
            self.assertFalse(_fresh_nobitex({"lastUpdate": invalid_stamp}, 1_700_000_100))

    @patch("live.single_exchange_scan.time.time", return_value=1_700_000_100)
    def test_reuses_symbol_timestamp_across_candidate_triangles(self, _clock):
        client = FakeWallex({"USDTTMN": 1_700_000_090,
                             "BTCUSDT": 1_700_000_090,
                             "BTCTMN": 1_700_000_090,
                             "ETHTMN": 1_700_000_090})
        candidates = [triangle(("USDTTMN", "BTCUSDT", "BTCTMN")),
                      triangle(("USDTTMN", "BTCUSDT", "ETHTMN"))]
        accepted, rejected = _filter_fresh_wallex_triangles(candidates, client)
        self.assertEqual(len(accepted), 2)
        self.assertEqual(rejected, [])
        self.assertEqual(client.calls.count("USDTTMN"), 1)
        self.assertEqual(client.calls.count("BTCUSDT"), 1)


    @patch("live.single_exchange_scan._filter_fresh_wallex_triangles")
    @patch("live.single_exchange_scan.scan_exchange_triangles")
    def test_optional_rejected_result_preserves_legacy_contract_and_exposes_stale(
        self, scan_mock, freshness_mock
    ):
        stale = triangle(("USDTTMN", "BTCUSDT", "BTCTMN"))
        scan_mock.return_value = [stale]
        freshness_mock.return_value = ([], [(stale, "BTCUSDT:timestamp_unavailable")])

        legacy = _scan_fresh_wallex_triangles(
            "wallex", {}, 1000, 0.001, 0.001, FakeWallex({})
        )
        self.assertEqual(len(legacy), 3)

        expanded = _scan_fresh_wallex_triangles(
            "wallex", {}, 1000, 0.001, 0.001, FakeWallex({}),
            include_rejected=True
        )
        self.assertEqual(len(expanded), 4)
        self.assertEqual(expanded[0], [])
        self.assertEqual(expanded[2], 1)
        self.assertEqual(expanded[3], [(stale, "BTCUSDT:timestamp_unavailable")])


class FakeHTTPResponse:
    def __init__(self, body, headers):
        self._body = body
        self.headers = headers

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self._body


class WallexRecentTradesHTTPTests(unittest.TestCase):
    def _response(self, cache_status):
        import json
        body = {
            "success": True,
            "result": {
                "latestTrades": [{
                    "symbol": "USDTTMN",
                    "timestamp": "2026-12-15T19:43:49Z",
                }]
            },
        }
        return FakeHTTPResponse(
            json.dumps(body).encode("utf-8"),
            {"X-Cache-Status": cache_status},
        )

    @patch("live.exchanges.urlopen")
    def test_cached_recent_trades_response_fails_closed_and_sends_no_cache(self, urlopen_mock):
        urlopen_mock.return_value = self._response("HIT")
        client = WallexClient()

        with self.assertRaisesRegex(RuntimeError, "served from cache"):
            client.get_latest_trade_timestamp("USDTTMN")

        request = urlopen_mock.call_args.args[0]
        self.assertEqual(request.get_header("Cache-control"), "no-cache, max-age=0")
        self.assertEqual(request.get_header("Pragma"), "no-cache")

    @patch("live.exchanges.urlopen")
    def test_cache_miss_recent_trades_response_returns_exchange_timestamp(self, urlopen_mock):
        from datetime import datetime, timezone

        urlopen_mock.return_value = self._response("MISS")
        client = WallexClient()

        stamp = client.get_latest_trade_timestamp("USDTTMN")
        expected = datetime(2026, 12, 15, 19, 43, 49, tzinfo=timezone.utc).timestamp()
        self.assertEqual(stamp, expected)


if __name__ == "__main__":
    unittest.main()
