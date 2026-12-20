import unittest
import json
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from live import opportunity_notify
from live.single_exchange_scan import _filter_wallex_market_stats
from live.exchanges import BitpinPublicClient, WallexClient, NobitexClient, wallex_bulk_snapshot_is_eligible
from live.cycle import (_top_of_book,_valid_orderbook,_orderbook_rejection_reason,_net_pct,_net_profit_quote,ArbitrageOpportunity,execute_opportunity,execute_fiat_paper_opportunity,
                        _level_price_qty,_buy_for_quote,_sell_base,
                        _nobitex_rial_book_to_toman,_book_levels,_wallex_book_with_single_fallback,_timestamp_epoch,_timestamp_age_seconds,_book_diagnostic,_wallex_stats_consistent,scan_opportunities,_wallex_trade_age_is_fresh,WALLEX_MAX_TRADE_AGE_SECONDS)

class ScannerTests(unittest.TestCase):
    def test_wallex_market_stats_rejection_logs_bounded_raw_reference_and_book_prices(self):
        class FakeWallex:
            def get_market_constraints(self, symbol):
                return {
                    "stats_bid": None,
                    "stats_ask": 101.0,
                    "stats_bid_raw": "'not-a-number'",
                    "stats_ask_raw": "'101.0'",
                    "stats_invalid": True,
                    "stats_invalid_fields": ("bidPrice",),
                }
        books = {"TESTUSDT": {
            "bid": [{"price": "99", "quantity": "2"}],
            "ask": [{"price": "100", "quantity": "3"}],
        }}
        with self.assertLogs("live.single_exchange_scan", level="WARNING") as captured:
            accepted, rejected = _filter_wallex_market_stats(books, FakeWallex())
        self.assertEqual(accepted, {})
        self.assertEqual(len(rejected), 1)
        message = "\n".join(captured.output)
        self.assertIn("stats_bid_raw", message)
        self.assertIn("not-a-number", message)
        self.assertIn("book_bid=99", message)
        self.assertIn("book_ask=100", message)
        self.assertNotIn("\nnot-a-number", message)

    def test_wallex_market_stats_divergence_logs_bounded_raw_book_levels(self):
        class FakeWallex:
            def get_market_constraints(self, symbol):
                return {
                    "stats_bid": 0.0643,
                    "stats_ask": 0.0654,
                    "stats_bid_raw": "'0.0643000000000000'",
                    "stats_ask_raw": "'0.0654000000000000'",
                    "stats_invalid": False,
                    "stats_invalid_fields": (),
                }
        books = {"BATUSDT": {
            "bid": [{"price": "0.0001", "quantity": "1200"}],
            "ask": [{"price": "0.25", "quantity": "3"}],
        }}
        with self.assertLogs("live.single_exchange_scan", level="WARNING") as captured:
            accepted, rejected = _filter_wallex_market_stats(books, FakeWallex())
        self.assertEqual(accepted, {})
        self.assertEqual(rejected, [("BATUSDT", "market_stats_divergence_or_invalid_book")])
        message = "\\n".join(captured.output)
        self.assertIn("book_levels=", message)
        self.assertIn("0.0001", message)
        self.assertIn("0.25", message)
        diagnostic_line = next(line for line in captured.output if "book_levels=" in line)
        self.assertLessEqual(len(diagnostic_line), 900)

    def test_wallex_bulk_snapshot_requires_cache_miss_and_bounded_http_age(self):
        good = {
            "response_status": 200,
            "cache_status": "MISS",
            "response_age_upper_bound_seconds": 2.0,
            "request_elapsed_seconds": 0.5,
        }
        self.assertEqual(wallex_bulk_snapshot_is_eligible(good), (True, "eligible_http_snapshot"))
        for status in ("HIT", "BYPASS", None, "unknown"):
            meta = dict(good, cache_status=status)
            ok, reason = wallex_bulk_snapshot_is_eligible(meta)
            self.assertFalse(ok, status)
            self.assertIn("cache_status", reason)
        self.assertFalse(wallex_bulk_snapshot_is_eligible(dict(good, response_status=503))[0])
        self.assertFalse(wallex_bulk_snapshot_is_eligible(dict(good, response_age_upper_bound_seconds=None))[0])
        self.assertFalse(wallex_bulk_snapshot_is_eligible(dict(good, response_age_upper_bound_seconds=179.8))[0])
        self.assertFalse(wallex_bulk_snapshot_is_eligible(dict(good, request_elapsed_seconds=2.0,
                                                               response_age_upper_bound_seconds=179.0))[0])
    def test_cross_exchange_wallex_freshness_uses_strict_180_second_window(self):
        self.assertEqual(WALLEX_MAX_TRADE_AGE_SECONDS,180)
        self.assertTrue(_wallex_trade_age_is_fresh(180.0))
        self.assertFalse(_wallex_trade_age_is_fresh(180.1))
        self.assertTrue(_wallex_trade_age_is_fresh(-30.0))
        self.assertFalse(_wallex_trade_age_is_fresh(-30.1))
        self.assertFalse(_wallex_trade_age_is_fresh(float("inf")))

    def test_timestamp_parser_accepts_milliseconds_and_iso8601(self):
        self.assertEqual(_timestamp_epoch(1700000000000),1700000000.0)
        self.assertEqual(_timestamp_epoch("2026-12-01T09:00:00Z"),1796115600.0)
        self.assertIsNone(_timestamp_epoch("not-a-timestamp"))

    def test_timestamp_age_detects_old_and_future_values(self):
        self.assertEqual(_timestamp_age_seconds(1700000000,now=1700000180),180.0)
        self.assertEqual(_timestamp_age_seconds(1700000300,now=1700000000),-300.0)

    def test_wallex_recent_trade_timestamp_parsing(self):
        payload={"success":True,"result":{"latestTrades":[
            {"symbol":"BTCUSDT","timestamp":"2026-12-01T09:00:00Z"},
            {"symbol":"BTCUSDT","timestamp":"2026-12-01T09:01:00Z"},
        ]}}
        class Response:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen",return_value=Response()) as mocked:
            stamp=WallexClient().get_latest_trade_timestamp("BTCUSDT")
        self.assertEqual(stamp,1796115660.0)
        self.assertTrue(mocked.call_args.args[0].full_url.endswith("/v1/trades?symbol=BTCUSDT"))

    def test_wallex_recent_trades_accepts_symbol_filtered_payload_without_symbol_field(self):
        payload={"success":True,"result":{"latestTrades":[
            {"timestamp":"2026-12-01T09:01:00Z"},
        ]}}
        class Response:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen",return_value=Response()):
            stamp=WallexClient().get_latest_trade_timestamp("BTCUSDT")
        self.assertEqual(stamp,1796115660.0)

    def test_wallex_recent_trades_rejects_symbol_mismatch(self):
        payload={"success":True,"result":{"latestTrades":[
            {"symbol":"ETHUSDT","timestamp":"2026-12-01T09:01:00Z"},
        ]}}
        class Response:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen",return_value=Response()):
            with self.assertRaisesRegex(RuntimeError,"symbol-mismatched"):
                WallexClient().get_latest_trade_timestamp("BTCUSDT")

    def test_wallex_stats_guard_rejects_material_price_divergence(self):
        self.assertTrue(_wallex_stats_consistent(99.0,101.0,99.5,101.5))
        self.assertFalse(_wallex_stats_consistent(99.0,130.0,99.5,101.5))
        self.assertFalse(_wallex_stats_consistent(50.0,101.0,99.5,101.5))
        self.assertTrue(_wallex_stats_consistent(99.0,101.0,None,None))
        self.assertFalse(_wallex_stats_consistent(99.0,101.0,50.0,None))
        self.assertFalse(_wallex_stats_consistent(99.0,101.0,None,150.0))
        self.assertFalse(_wallex_stats_consistent(float("nan"),101.0,99.5,101.5))
        self.assertFalse(_wallex_stats_consistent(99.0,float("inf"),99.5,101.5))
        self.assertFalse(_wallex_stats_consistent(99.0,101.0,99.5,float("nan")))

    def test_wallex_market_constraints_expose_independent_stats_prices(self):
        payload={"success":True,"result":{"symbols":{"XPLUSDT":{
            "minNotional":"10","minQty":"1","quoteAsset":"USDT",
            "stats":{"bidPrice":"0.0468","askPrice":"0.0473","lastPrice":"0.0470"}
        }}}}
        class Response:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen",return_value=Response()):
            rules=WallexClient().get_market_constraints("XPLUSDT")
        self.assertEqual(rules["stats_bid"],0.0468)
        self.assertEqual(rules["stats_ask"],0.0473)
        self.assertEqual(rules["stats_last"],0.0470)

    def test_wallex_market_constraints_reject_non_finite_stats_prices(self):
        for raw in ("Infinity", "NaN", "-Infinity"):
            payload={"success":True,"result":{"symbols":{"XPLUSDT":{
                "minNotional":"10","minQty":"1","quoteAsset":"USDT",
                "stats":{"bidPrice":raw,"askPrice":"0.0473","lastPrice":raw}
            }}}}
            class Response:
                def __enter__(self): return self
                def __exit__(self,*args): return False
                def read(self): return json.dumps(payload).encode()
            with patch("live.exchanges.urlopen",return_value=Response()):
                rules=WallexClient().get_market_constraints("XPLUSDT")
            self.assertIsNone(rules["stats_bid"],raw)
            self.assertEqual(rules["stats_ask"],0.0473)
            self.assertIsNone(rules["stats_last"],raw)
            self.assertTrue(rules["stats_invalid"])
            self.assertEqual(rules["stats_invalid_fields"], ("bidPrice", "lastPrice"))

    def test_wallex_bulk_orderbooks_parse_documented_result_map(self):
        payload = {"success": True, "result": {
            "BTCUSDT": {"bids": [["10", "2"]], "asks": [["11", "3"]]},
            "USDTTMN": {"bids": [["60000", "4"]], "asks": [["61000", "5"]]},
        }}
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen", return_value=Response()) as mocked:
            books = WallexClient().get_all_depths()
        self.assertIn("BTCUSDT", books)
        self.assertIn("USDTTMN", books)
        self.assertTrue(mocked.call_args.args[0].full_url.endswith("/v2/depth/all"))

    def test_wallex_single_depth_sends_no_cache_and_rejects_cache_hit(self):
        payload = {"success": True, "result": {
            "bid": [{"price": "99", "quantity": 2}],
            "ask": [{"price": "101", "quantity": 3}],
        }}
        class Response:
            headers = {"X-Cache-Status": "HIT"}
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen", return_value=Response()) as mocked:
            with self.assertRaisesRegex(RuntimeError, "served from cache"):
                WallexClient().get_depth("BTCUSDT")
        request = mocked.call_args.args[0]
        self.assertEqual(request.get_header("Cache-control"), "no-cache, max-age=0")
        self.assertEqual(request.get_header("Pragma"), "no-cache")
        self.assertTrue(request.full_url.endswith("/v1/depth?symbol=BTCUSDT"))

    def test_wallex_single_depth_accepts_cache_miss(self):
        payload = {"success": True, "result": {
            "bid": [{"price": "99", "quantity": 2}],
            "ask": [{"price": "101", "quantity": 3}],
        }}
        class Response:
            headers = {"X-Cache-Status": "MISS"}
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen", return_value=Response()):
            result = WallexClient().get_depth("BTCUSDT")
        self.assertEqual(result, payload)

    def test_wallex_single_depth_records_safe_http_diagnostics(self):
        payload = {"success": True, "result": {
            "bid": [{"price": "99", "quantity": 2}],
            "ask": [{"price": "101", "quantity": 3}],
        }}
        class Response:
            status = 200
            headers = {"X-Cache-Status": "MISS", "Server": "edge"}
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(payload).encode()
        client = WallexClient()
        with patch("live.exchanges.urlopen", return_value=Response()):
            result = client.get_depth("BTCUSDT")
        self.assertEqual(result, payload)
        meta = client.last_single_depth_meta
        self.assertEqual(meta["symbol"], "BTCUSDT")
        self.assertEqual(meta["response_status"], 200)
        self.assertEqual(meta["cache_status"], "MISS")
        self.assertEqual(meta["bid_count"], 1)
        self.assertEqual(meta["ask_count"], 1)
        self.assertIsInstance(meta["elapsed_seconds"], float)
        self.assertIsNone(meta["error_type"])

    def test_wallex_bulk_snapshot_records_http_freshness_headers(self):
        payload = {"success": True, "result": {
            "USDTTMN": {"bid": [["60000", "4"]], "ask": [["61000", "5"]]},
        }}
        class Response:
            status = 200
            headers = {
                "Date": "Mon, 14 Dec 2026 18:30:24 GMT",
                "Age": "0",
                "Cache-Control": "max-age=1",
                "X-Cache-Status": "MISS",
            }
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(payload).encode()
        client = WallexClient()
        with patch("live.exchanges.urlopen", return_value=Response()) as mocked, \
             patch("live.exchanges.time.time", side_effect=[1797273024.5, 1797273025.25, 1797273025.5]), \
             patch("live.exchanges.time.monotonic", side_effect=[10.0, 10.5]):
            books = client.get_all_depths()
        request = mocked.call_args.args[0]
        self.assertEqual(request.get_header("Cache-control"), "no-cache, max-age=0")
        self.assertEqual(request.get_header("Pragma"), "no-cache")
        self.assertIn("USDTTMN", books)
        meta = client.last_depth_snapshot_meta
        self.assertEqual(meta["cache_status"], "MISS")
        self.assertEqual(meta["cache_control"], "max-age=1")
        self.assertEqual(meta["age_header_seconds"], 0.0)
        self.assertEqual(meta["date_delta_seconds"], 1.25)
        self.assertEqual(meta["response_age_lower_bound_seconds"], 1.25)
        self.assertEqual(meta["response_age_upper_bound_seconds"], 2.25)
        self.assertEqual(meta["request_elapsed_seconds"], 0.5)
        self.assertEqual(meta["response_status"], 200)
        self.assertIsNotNone(meta["date_epoch"])
        self.assertGreaterEqual(meta["books_count"], 1)
        self.assertIsNone(meta["exchange_timestamp"])

    def test_nobitex_bulk_orderbooks_map_irt_to_tmn(self):
        payload = {"status": "ok",
            "BTCIRT": {"bids": [["1000000", "2"]], "asks": [["1010000", "3"]], "lastUpdate": 123},
            "USDTIRT": {"bids": [["600000", "4"]], "asks": [["610000", "5"]], "lastUpdate": 123},
            "BTCUSDT": {"bids": [["10", "2"]], "asks": [["11", "3"]], "lastUpdate": 123},
        }
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen", return_value=Response()) as mocked:
            books = NobitexClient().get_all_depths()
        self.assertIn("BTCTMN", books)
        self.assertIn("USDTTMN", books)
        self.assertIn("BTCUSDT", books)
        self.assertTrue(mocked.call_args.args[0].full_url.endswith("/v3/orderbook/all"))

    def test_nobitex_bulk_orderbooks_reject_failed_payload(self):
        payload = {"status": "failed", "message": "blocked"}
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen", return_value=Response()):
            with self.assertRaisesRegex(RuntimeError, "not successful"):
                NobitexClient().get_all_depths()

    def test_book_diagnostic_captures_shape_and_first_levels(self):
        book={"lastUpdate":123,"bids":[["10","2"],["9","3"],["8","4"],["7","5"]],
              "asks":[["11","1"]]}
        diagnostic=_book_diagnostic(book)
        self.assertEqual(diagnostic["lastUpdate"],123)
        self.assertEqual(diagnostic["bids"],["['10', '2']","['9', '3']","['8', '4']"])
        self.assertEqual(diagnostic["asks"],["['11', '1']"])
        self.assertIn("bids",diagnostic["keys"])

    def test_orderbook_list_levels(self):
        self.assertEqual(_top_of_book({"bids":[["100","2"]],"asks":[["102","3"]]}),(100.0,102.0))
    def test_orderbook_wrapped(self):
        self.assertEqual(_top_of_book({"result":{"bids":[[99,1]],"asks":[[101,1]]}}),(99.0,101.0))
    def test_invalid_book(self):
        self.assertEqual(_top_of_book({}),(0.0,0.0))

    def test_orderbook_rejection_reason_classifies_empty_and_crossed_books(self):
        self.assertEqual(_orderbook_rejection_reason(0.0, 0.0), "empty_both_sides")
        self.assertEqual(_orderbook_rejection_reason(0.0, 101.0), "empty_bid")
        self.assertEqual(_orderbook_rejection_reason(99.0, 0.0), "empty_ask")
        self.assertEqual(_orderbook_rejection_reason(101.0, 100.0), "locked_or_crossed")
        self.assertEqual(_orderbook_rejection_reason(100.0, 121.0), "spread_over_limit")
        self.assertIsNone(_orderbook_rejection_reason(99.0, 100.0))

    def test_empty_wallex_bulk_book_recovers_from_single_market_endpoint(self):
        class FakeWallex:
            def __init__(self): self.calls=[]
            def get_depth(self,symbol):
                self.calls.append(symbol)
                return {"success":True,"result":{
                    "bid":[{"price":"99","quantity":2}],
                    "ask":[{"price":"101","quantity":3}],
                }}
        client=FakeWallex()
        recovered,used=_wallex_book_with_single_fallback(client,"ABCUSDT",{"bid":[],"ask":[]})
        self.assertTrue(used)
        self.assertEqual(client.calls,["ABCUSDT"])
        self.assertEqual(_top_of_book(recovered),(99.0,101.0))

    def test_failed_wallex_single_recovery_discards_suspicious_bulk_book(self):
        class FakeWallex:
            def get_depth(self,symbol):
                raise RuntimeError("temporary endpoint failure")
        suspicious={"bid":[{"price":"50","quantity":2}],
                    "ask":[{"price":"150","quantity":3}]}
        recovered,used=_wallex_book_with_single_fallback(
            FakeWallex(),"ABCUSDT",suspicious,force_refresh=True
        )
        self.assertFalse(used)
        self.assertEqual(recovered,{})
        self.assertEqual(_top_of_book(recovered),(0.0,0.0))
        self.assertFalse(_valid_orderbook(*_top_of_book(recovered)))

    def test_invalid_wallex_single_recovery_discards_suspicious_bulk_book(self):
        class FakeWallex:
            def get_depth(self,symbol):
                return {"bid":[{"price":"50","quantity":2}],
                        "ask":[{"price":"150","quantity":3}]}
        suspicious={"bid":[{"price":"50","quantity":2}],
                    "ask":[{"price":"150","quantity":3}]}
        recovered,used=_wallex_book_with_single_fallback(
            FakeWallex(),"ABCUSDT",suspicious,force_refresh=True
        )
        self.assertFalse(used)
        self.assertEqual(recovered,{})
        self.assertFalse(_valid_orderbook(*_top_of_book(recovered)))

    def test_valid_wallex_bulk_book_does_not_make_single_market_request(self):
        class FakeWallex:
            def get_depth(self,symbol): raise AssertionError("unexpected fallback")
        book={"bid":[{"price":"99","quantity":2}],"ask":[{"price":"101","quantity":3}]}
        recovered,used=_wallex_book_with_single_fallback(FakeWallex(),"ABCUSDT",book)
        self.assertFalse(used)
        self.assertIs(recovered,book)

    def test_invalid_wide_wallex_bulk_book_is_refreshed_before_rejection(self):
        class FakeWallex:
            def __init__(self): self.calls=[]
            def get_depth(self,symbol):
                self.calls.append(symbol)
                return {"success":True,"result":{
                    "bid":[{"price":"99","quantity":2}],
                    "ask":[{"price":"101","quantity":3}],
                }}
        client=FakeWallex()
        invalid={"bid":[{"price":"50","quantity":2}],
                 "ask":[{"price":"150","quantity":3}]}
        recovered,used=_wallex_book_with_single_fallback(
            client,"ABCUSDT",invalid,force_refresh=False
        )
        self.assertTrue(used)
        self.assertEqual(client.calls,["ABCUSDT"])
        self.assertEqual(_top_of_book(recovered),(99.0,101.0))

    def test_suspicious_wallex_bulk_book_can_be_refreshed_on_cross_venue_signal(self):
        class FakeWallex:
            def __init__(self): self.calls=[]
            def get_depth(self,symbol):
                self.calls.append(symbol)
                return {"success":True,"result":{
                    "bid":[{"price":"99","quantity":2}],
                    "ask":[{"price":"101","quantity":3}],
                }}
        client=FakeWallex()
        suspicious={"bid":[{"price":"50","quantity":2}],
                    "ask":[{"price":"150","quantity":3}]}
        recovered,used=_wallex_book_with_single_fallback(
            client,"ABCUSDT",suspicious,force_refresh=True
        )
        self.assertTrue(used)
        self.assertEqual(client.calls,["ABCUSDT"])
        self.assertEqual(_top_of_book(recovered),(99.0,101.0))
    def test_locked_or_crossed_books_are_rejected(self):
        self.assertFalse(_valid_orderbook(0.0, 100.0))
        self.assertFalse(_valid_orderbook(100.0, 100.0))
        self.assertFalse(_valid_orderbook(101.0, 100.0))
        self.assertTrue(_valid_orderbook(99.0, 100.0))

    def test_implausibly_wide_books_are_rejected(self):
        self.assertFalse(_valid_orderbook(1.09, 1640.0))
        self.assertFalse(_valid_orderbook(330.05, 450.0))
        self.assertTrue(_valid_orderbook(100.0, 119.9))

    def test_net_is_below_gross(self):
        self.assertLess(_net_pct(100,101),1.0)

    def test_net_quote_deducts_both_fees_and_slippage_on_both_legs(self):
        # Defaults: 0.25% fee per side and 20 bps slippage per side.
        net = _net_profit_quote(100.0, 102.0)
        expected = 2.0 - 0.25 - 0.255 - 0.404
        self.assertAlmostEqual(net, expected)
        self.assertAlmostEqual(_net_pct(100.0, 102.0), expected)

    def test_nobitex_rial_orderbook_is_normalized_to_toman(self):
        book = {"bids": [["1000000", "2.5"]], "asks": [["1010000", "3.0"]]}
        converted = _nobitex_rial_book_to_toman(book)
        self.assertEqual(_top_of_book(converted), (100000.0, 101000.0))
        self.assertEqual(_book_levels(converted, "bids"), [(100000.0, 2.5)])
        self.assertEqual(_book_levels(converted, "asks"), [(101000.0, 3.0)])

    def test_bitpin_public_ticker_fallback_returns_fresh_toman_price(self):
        payload = {"results": [{
            "code": "USDT_IRT", "price": "68500",
            "price_info": {"created_at": time.time() - 10},
        }]}
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen", return_value=Response()):
            self.assertEqual(BitpinPublicClient().get_usdt_toman_rate(), 68500.0)

    def test_bitpin_public_ticker_fallback_rejects_missing_timestamp(self):
        payload = {"results": [{"code": "USDT_IRT", "price": "68500"}]}
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen", return_value=Response()):
            with self.assertRaisesRegex(RuntimeError, "timestamp"):
                BitpinPublicClient().get_usdt_toman_rate()

    def test_bitpin_public_ticker_fallback_rejects_stale_price(self):
        payload = {"results": [{
            "code": "USDT_IRT", "price": "68500",
            "price_info": {"created_at": time.time() - 600},
        }]}
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return json.dumps(payload).encode()
        with patch("live.exchanges.urlopen", return_value=Response()):
            with self.assertRaisesRegex(RuntimeError, "stale"):
                BitpinPublicClient().get_usdt_toman_rate()

    def test_level_price_quantity_pair(self):
        self.assertEqual(_level_price_qty([100, 2]), (100.0, 2.0))

    def test_buy_quote_across_depth(self):
        fill = _buy_for_quote([(10.0, 0.5), (11.0, 1.0)], 10.0)
        self.assertIsNotNone(fill)
        base, spent = fill
        self.assertAlmostEqual(spent, 10.0)
        self.assertAlmostEqual(base, 0.5 + (5.0 / 11.0))

    def test_sell_base_across_depth(self):
        proceeds = _sell_base([(12.0, 0.25), (11.0, 0.5)], 0.5)
        self.assertAlmostEqual(proceeds, 5.75)

    def test_buy_rejects_insufficient_depth(self):
        self.assertIsNone(_buy_for_quote([(10.0, 0.1)], 10.0))

    def test_fiat_paper_ledger_records_toman_pnl_and_is_idempotent(self):
        opp=ArbitrageOpportunity("BTCTMN","wallex","nobitex",100000,101000,0.6,estimated_net_profit_quote=50000,quote_currency="TOMAN")
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "FIAT_PAPER_LEDGER_PATH": str(Path(tmp)/"orders.json"),
                "FIAT_PAPER_RISK_STATE_PATH": str(Path(tmp)/"risk.json"),
                "SUPABASE_DB_URL": "",
            }):
                first=execute_fiat_paper_opportunity(opp,10_000_000,execution_id="test-cycle")
                second=execute_fiat_paper_opportunity(opp,10_000_000,execution_id="test-cycle")
                risk=json.loads((Path(tmp)/"risk.json").read_text(encoding="utf-8"))
                self.assertEqual(risk["trade_count"],1)
                self.assertEqual(len(risk["recorded_execution_ids"]),1)
        self.assertTrue(first["executed"])
        self.assertEqual(first["gross_pnl_toman"],100000.0)
        self.assertGreater(first["fees_toman"],0)
        self.assertEqual(first["slippage_cost_toman"],40200.0)
        self.assertAlmostEqual(first["paper_pnl_toman"],9550.0)
        self.assertTrue(first["reconciliation"]["ok"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(first["paper_pnl_toman"],second["paper_pnl_toman"])
        self.assertEqual(first["trade_count"],1)
        self.assertEqual(second["trade_count"],1)


    def test_public_scan_alert_is_explicitly_theoretical_and_not_inventory_checked(self):
        opp=ArbitrageOpportunity("BTCTMN","wallex","nobitex",100000,101000,0.5,
                                 estimated_net_profit_quote=500,quote_currency="TOMAN")
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN":"test-token",
                "TELEGRAM_CHAT_ID":"test-chat",
                "TELEGRAM_ALERT_STATE":str(Path(tmp)/"alerts.json"),
            }):
                with patch.object(opportunity_notify,"PUBLIC_SCAN_ONLY",True):
                    with patch.object(opportunity_notify,"send_message") as send:
                        opportunity_notify.notify_opportunities([opp])
        message=send.call_args.args[0]
        self.assertIn("موجودی حساب‌ها بررسی نشده",message)
        self.assertIn("بدون شبیه‌سازی سفارش",message)
        self.assertIn("PUBLIC_THEORETICAL",message)

    def test_paper_alert_does_not_claim_inventory_verified(self):
        opp=ArbitrageOpportunity("BTCTMN","wallex","nobitex",100000,101000,0.5,
                                 estimated_net_profit_quote=500,quote_currency="TOMAN")
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN":"test-token",
                "TELEGRAM_CHAT_ID":"test-chat",
                "TELEGRAM_ALERT_STATE":str(Path(tmp)/"alerts.json"),
            }):
                with patch.object(opportunity_notify,"PUBLIC_SCAN_ONLY",False):
                    with patch.object(opportunity_notify,"send_message") as send:
                        opportunity_notify.notify_opportunities([opp])
        message=send.call_args.args[0]
        self.assertIn("PAPER ONLY",message)
        self.assertIn("BALANCE_STATUS_UNKNOWN",message)
        self.assertIn("نامشخص=1",message)

    def test_telegram_report_separates_near_misses_and_shows_threshold_gap(self):
        diagnostic = {
            "symbol": "TESTUSDT",
            "reason": "سود خالص پس از کارمزد و لغزش کمتر از حداقل تعیین‌شده است",
            "estimated_net_pct": 1.75,
            "estimated_net_quote": 0.175,
            "quote_currency": "USDT",
            "buy_exchange": "wallex",
            "sell_exchange": "nobitex",
            "required_net_pct": 2.25,
            "quote_amount": 10.0,
        }
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(Path(tmp) / "alerts.json"),
            }):
                with patch.object(opportunity_notify, "PUBLIC_SCAN_ONLY", False):
                    with patch.object(opportunity_notify, "send_message") as send:
                        opportunity_notify.notify_opportunities(
                            [], rejected_diagnostics=[diagnostic]
                        )
        message = send.call_args.args[0]
        self.assertIn("بهترین مسیرهای نزدیک به حداقل سود", message)
        self.assertIn("فاصله تا حد: 0.500 واحد درصد", message)
        self.assertIn("1.750٪", message)
        self.assertIn("2.250٪", message)
        self.assertNotIn("موارد ردشده در کنترل ایمنی", message)
        self.assertIn("وارد صف اجرا نمی‌شوند", message)

    def test_telegram_report_ignores_malformed_non_finite_diagnostics_without_crashing(self):
        malformed = {
            "symbol": "BROKEN",
            "reason": "diagnostic data incomplete",
            "estimated_net_pct": "not-a-number",
            "estimated_net_quote": "nan",
            "required_net_pct": "inf",
            "age_seconds": "invalid",
            "buy_price": "bad",
            "sell_price": "inf",
        }
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(Path(tmp) / "alerts.json"),
            }):
                with patch.object(opportunity_notify, "PUBLIC_SCAN_ONLY", False):
                    with patch.object(opportunity_notify, "send_message") as send:
                        opportunity_notify.notify_opportunities(
                            [], rejected_diagnostics=[malformed]
                        )
        message = send.call_args.args[0]
        self.assertIn("موارد ردشده در کنترل ایمنی", message)
        self.assertIn("BROKEN", message)
        self.assertNotIn("nan", message.lower())
        self.assertNotIn("inf", message.lower())

    def test_telegram_report_bounds_untrusted_diagnostic_reason_length(self):
        oversized = {
            "symbol": "LONGREASON",
            "reason": "x" * 5000,
            "estimated_net_pct": -1.0,
            "estimated_net_quote": -0.1,
            "quote_currency": "USDT",
        }
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict("os.environ", {
                "TELEGRAM_BOT_TOKEN": "test-token",
                "TELEGRAM_CHAT_ID": "test-chat",
                "TELEGRAM_ALERT_STATE": str(Path(tmp) / "alerts.json"),
            }):
                with patch.object(opportunity_notify, "PUBLIC_SCAN_ONLY", False):
                    with patch.object(opportunity_notify, "send_message") as send:
                        opportunity_notify.notify_opportunities(
                            [], rejected_diagnostics=[oversized]
                        )
        message = send.call_args.args[0]
        self.assertLessEqual(len(message), 3900)
        self.assertIn("رد شد:", message)
        self.assertNotIn("x" * 301, message)

    def test_scanner_reports_profitable_but_below_threshold_near_miss(self):
        class FakeExchange:
            def __init__(self, book):
                self.book = book
            def get_market_constraints(self, symbol):
                return {"min_notional": 1.0, "min_qty": 0.0,
                        "stats_bid": None, "stats_ask": None}
            def get_depth(self, symbol):
                return self.book

        wallex = FakeExchange({
            "bids": [["99", "2"]],
            "asks": [["100", "2"]],
        })
        nobitex = FakeExchange({
            "bids": [["102", "2"]],
            "asks": [["103", "2"]],
        })
        diagnostics = []
        opportunities = scan_opportunities(
            wallex, nobitex, ["TESTUSDT"], quote_amount=10.0,
            diagnostics=diagnostics,
        )
        self.assertEqual(opportunities, [])
        near_misses = [
            row for row in diagnostics
            if row.get("buy_exchange") == "wallex"
            and row.get("sell_exchange") == "nobitex"
        ]
        self.assertEqual(len(near_misses), 1)
        self.assertGreater(near_misses[0]["estimated_net_pct"], 0)
        self.assertLess(near_misses[0]["estimated_net_pct"],
                        near_misses[0]["required_net_pct"])
        self.assertIn("کمتر از حداقل", near_misses[0]["reason"])

    def test_live_fails_closed(self):
        opp=ArbitrageOpportunity("BTCIRT","wallex","nobitex",100,110,1.0)
        result=execute_opportunity(opp,live=True,amount_usdt=10)
        self.assertIn("LIVE_LOCKED",result["error"])
        self.assertFalse(result["executed"])

if __name__=="__main__": unittest.main()


class ScanStatsTests(unittest.TestCase):
    class FakeExchange:
        def __init__(self, book, minimum=1.0):
            self.book = book
            self.minimum = minimum
        def get_market_constraints(self, symbol):
            return {"min_notional": self.minimum, "min_qty": 0.0,
                    "stats_bid": None, "stats_ask": None}
        def get_depth(self, symbol):
            return self.book

    def test_scan_stats_count_minimum_order_rejections_before_book_fetch(self):
        book = {"bids": [["99", "5"]], "asks": [["100", "5"]]}
        wallex = self.FakeExchange(book, minimum=100.0)
        nobitex = self.FakeExchange(book, minimum=100.0)
        stats = {}
        result = scan_opportunities(wallex, nobitex, ["TESTUSDT"],
                                    quote_amount=10.0, scan_stats=stats)
        self.assertEqual(result, [])
        self.assertEqual(stats["symbols_requested"], 1)
        self.assertEqual(stats["minimum_blocked"], 1)
        self.assertEqual(stats["orderbooks_attempted"], 0)
        self.assertEqual(stats["orderbooks_received"], 0)

    def test_scan_stats_classify_invalid_books_by_exchange_and_reason(self):
        wallex = self.FakeExchange({"bids": [], "asks": [["100", "5"]]})
        nobitex = self.FakeExchange({
            "bids": [["100", "5"]], "asks": [["130", "5"]],
        })
        stats = {}
        result = scan_opportunities(
            wallex, nobitex, ["TESTUSDT"], quote_amount=10.0,
            scan_stats=stats,
        )
        self.assertEqual(result, [])
        self.assertEqual(stats["invalid_orderbooks"], 1)
        self.assertEqual(stats["wallex_empty"], 1)
        self.assertEqual(stats["nobitex_wide"], 1)
        self.assertEqual(stats["wallex_wide"], 0)
        self.assertEqual(stats["nobitex_empty"], 0)

    def test_failed_wallex_recovery_keeps_original_wide_spread_classification(self):
        class BulkWallex(self.FakeExchange):
            last_depth_snapshot_meta = {
                "response_status": 200,
                "cache_status": "MISS",
                "response_age_upper_bound_seconds": 2.0,
                "request_elapsed_seconds": 0.5,
            }
            def get_all_depths(self):
                return {"TESTUSDT": {
                    "bid": [{"price": "50", "quantity": "5"}],
                    "ask": [{"price": "150", "quantity": "5"}],
                }}
        class BulkNobitex(self.FakeExchange):
            def get_all_depths(self):
                return {"TESTUSDT": {
                    "bids": [["110", "5"]], "asks": [["111", "5"]],
                    "lastUpdate": time.time() * 1000,
                }}
        wallex = BulkWallex({
            "bid": [{"price": "50", "quantity": "5"}],
            "ask": [{"price": "150", "quantity": "5"}],
        })
        nobitex = BulkNobitex({
            "bids": [["110", "5"]], "asks": [["111", "5"]],
            "lastUpdate": time.time() * 1000,
        })
        stats = {}
        result = scan_opportunities(
            wallex, nobitex, ["TESTUSDT"], quote_amount=10.0,
            scan_stats=stats,
        )
        self.assertEqual(result, [])
        self.assertEqual(stats["invalid_orderbooks"], 1)
        self.assertEqual(stats["wallex_wide"], 1)
        self.assertEqual(stats["wallex_empty"], 0)
        self.assertEqual(stats["wallex_recovery_attempted"], 1)
        self.assertEqual(stats["wallex_recovery_succeeded"], 0)
        self.assertEqual(stats["wallex_recovery_failed"], 1)

    def test_failed_wallex_refresh_preserves_initial_wide_spread_reason(self):
        class BulkWallex(self.FakeExchange):
            last_depth_snapshot_meta = {
                "response_status": 200,
                "cache_status": "MISS",
                "response_age_upper_bound_seconds": 2.0,
                "request_elapsed_seconds": 0.5,
            }
            def get_all_depths(self):
                return {"TESTUSDT": {
                    "bid": [{"price": "40", "quantity": "5"}],
                    "ask": [{"price": "50", "quantity": "5"}],
                }}
            def get_depth(self, symbol):
                return {"bid": [], "ask": []}
        class BulkNobitex(self.FakeExchange):
            def get_all_depths(self):
                return {"TESTUSDT": {
                    "bids": [["60", "5"]], "asks": [["61", "5"]],
                    "lastUpdate": time.time() * 1000,
                }}
        wallex = BulkWallex({
            "bid": [{"price": "40", "quantity": "5"}],
            "ask": [{"price": "50", "quantity": "5"}],
        })
        nobitex = BulkNobitex({
            "bids": [["60", "5"]], "asks": [["61", "5"]],
            "lastUpdate": time.time() * 1000,
        })
        stats = {}
        result = scan_opportunities(
            wallex, nobitex, ["TESTUSDT"], quote_amount=10.0,
            scan_stats=stats,
        )
        self.assertEqual(result, [])
        self.assertEqual(stats["invalid_orderbooks"], 1)
        self.assertEqual(stats["wallex_wide"], 1)
        self.assertEqual(stats["wallex_empty"], 0)
        self.assertEqual(stats["wallex_recovery_attempted"], 1)
        self.assertEqual(stats["wallex_recovery_succeeded"], 0)
        self.assertEqual(stats["wallex_recovery_failed"], 1)

    def test_scan_stats_count_valid_books_and_profit_rejections(self):
        wallex = self.FakeExchange({
            "bids": [["99", "5"]], "asks": [["100", "5"]],
        })
        nobitex = self.FakeExchange({
            "bids": [["110", "5"]], "asks": [["111", "5"]],
        })
        stats = {}
        result = scan_opportunities(wallex, nobitex, ["TESTUSDT"],
                                    quote_amount=10.0, scan_stats=stats)
        self.assertEqual(stats["symbols_requested"], 1)
        self.assertEqual(stats["orderbooks_attempted"], 1)
        self.assertEqual(stats["orderbooks_received"], 1)
        self.assertEqual(stats["qualifying_opportunities"], len(result))
        self.assertEqual(len(result), 1)
        self.assertGreaterEqual(stats["below_min_profit"], 1)
