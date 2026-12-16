import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
import multiprocessing
from types import SimpleNamespace
from unittest.mock import patch

from live.single_exchange import find_toman_triangles
from live.triangle_paper import simulate_triangle_paper, _leg_fill




def _triangle_paper_process_worker(triangle, books, execution_id, start_event, result_queue):
    start_event.wait(10)
    try:
        result = simulate_triangle_paper(
            triangle, books, fee_buy=0, fee_sell=0,
            slippage_bps=0, execution_id=execution_id,
        )
        result_queue.put({"ok": True, "result": result})
    except Exception as exc:
        result_queue.put({"ok": False, "error": repr(exc)})


class TrianglePaperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ledger_path = os.path.join(self.tmp.name, "triangle-ledger.json")
        self.risk_path = os.path.join(self.tmp.name, "triangle-risk.json")
        self.env = patch.dict(os.environ, {
            "TRIANGLE_PAPER_LEDGER_PATH": self.ledger_path,
            "TRIANGLE_PAPER_RISK_STATE_PATH": self.risk_path,
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.books = {
            "USDTTMN": {"bids": [["99", "10000"]], "asks": [["100", "10000"]]},
            "BTCUSDT": {"bids": [["10", "1000"]], "asks": [["10.1", "1000"]]},
            "BTCTMN": {"bids": [["1100", "1000"]], "asks": [["1110", "1000"]]},
        }
        self.triangle = find_toman_triangles(
            "wallex", self.books, 1000, fee_buy=0, fee_sell=0,
            slippage_bps=0, min_profit_pct=0.1,
        )[0]

    def test_records_three_filled_paper_legs_and_reconciles(self):
        result = simulate_triangle_paper(
            self.triangle, self.books, fee_buy=0, fee_sell=0,
            slippage_bps=0, execution_id="test-run-1",
        )
        self.assertTrue(result["executed"])
        self.assertTrue(result["paper"])
        self.assertEqual(len(result["order_ids"]), 3)
        self.assertEqual([leg["side"] for leg in result["legs"]], ["buy", "buy", "sell"])
        self.assertTrue(result["reconciliation"]["ok"])
        self.assertEqual(result["reconciliation"]["filled"], 3)
        self.assertAlmostEqual(result["paper_pnl_toman"], self.triangle.net_profit_toman)
        with open(self.risk_path, encoding="utf-8") as stream:
            risk = json.load(stream)
        self.assertEqual(risk["trade_count"], 1)

    def test_retry_is_idempotent_and_does_not_double_count_pnl(self):
        first = simulate_triangle_paper(
            self.triangle, self.books, fee_buy=0, fee_sell=0,
            slippage_bps=0, execution_id="stable-run",
        )
        second = simulate_triangle_paper(
            self.triangle, self.books, fee_buy=0, fee_sell=0,
            slippage_bps=0, execution_id="stable-run",
        )
        self.assertTrue(first["executed"])
        self.assertTrue(second["executed"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["trade_count"], 1)
        self.assertEqual(second["order_ids"], first["order_ids"])

    def test_projected_daily_loss_limit_blocks_before_any_paper_order(self):
        today = datetime.now(timezone.utc).date().isoformat()
        with open(self.risk_path, "w", encoding="utf-8") as stream:
            json.dump({
                "mode": "triangle-paper-risk",
                "day": today,
                "daily_pnl_toman": -900.0,
                "trade_count": 1,
                "last_trade_ts": 0.0,
                "recorded_execution_ids": [],
            }, stream)

        losing_triangle = SimpleNamespace(
            exchange="wallex",
            path=("TMN", "USDT", "BTC", "TMN"),
            markets=("USDTTMN", "BTCUSDT", "BTCTMN"),
            start_toman=1000.0,
            final_toman=900.0,
        )
        fills = [
            ({"side": "buy", "quantity": 1.0, "price": 1.0}, 950.0),
            ({"side": "buy", "quantity": 1.0, "price": 1.0}, 925.0),
            ({"side": "sell", "quantity": 1.0, "price": 1.0}, 900.0),
        ]
        with patch("live.triangle_paper.MAX_DAILY_LOSS_TOMAN", 1000.0):
            with patch("live.triangle_paper._leg_fill", side_effect=fills):
                result = simulate_triangle_paper(
                    losing_triangle,
                    {market: {} for market in losing_triangle.markets},
                    execution_id="projected-loss-limit",
                )

        self.assertFalse(result["executed"])
        self.assertEqual(result["error"], "TRIANGLE_PAPER_PROJECTED_DAILY_LOSS_LIMIT")
        self.assertAlmostEqual(result["projected_daily_pnl_toman"], -1000.0)
        self.assertFalse(os.path.exists(self.ledger_path))

    def test_missing_depth_fails_without_creating_orders(self):
        books = dict(self.books)
        books.pop("BTCUSDT")
        result = simulate_triangle_paper(
            self.triangle, books, fee_buy=0, fee_sell=0,
            slippage_bps=0, execution_id="missing-depth",
        )
        self.assertFalse(result["executed"])
        self.assertFalse(os.path.exists(self.ledger_path))

    def test_live_lock_blocks_paper_simulation(self):
        with patch("live.triangle_paper.ENABLE_LIVE_TRADING", True):
            result = simulate_triangle_paper(self.triangle, self.books, execution_id="locked")
        self.assertFalse(result["executed"])
        self.assertEqual(result["error"], "PAPER_LOCK_REQUIRED")
        self.assertFalse(os.path.exists(self.ledger_path))

    def test_unknown_quote_fee_tier_fails_closed(self):
        result = simulate_triangle_paper(
            self.triangle, self.books, fee_buy=0, fee_sell=0,
            slippage_bps=0, fee_schedule={"TMN": (0, 0)}, execution_id="unknown-fee",
        )
        self.assertFalse(result["executed"])
        self.assertFalse(os.path.exists(self.ledger_path))


    def test_malformed_persisted_risk_state_fails_closed(self):
        valid = {
            "mode": "triangle-paper-risk",
            "day": "2026-12-14",
            "daily_pnl_toman": 0.0,
            "trade_count": 0,
            "last_trade_ts": 0.0,
            "recorded_execution_ids": [],
        }
        invalid_states = []
        for field, value in (
            ("daily_pnl_toman", float("nan")),
            ("daily_pnl_toman", float("inf")),
            ("last_trade_ts", float("nan")),
            ("last_trade_ts", -1.0),
            ("trade_count", True),
            ("trade_count", -1),
            ("recorded_execution_ids", ["duplicate", "duplicate"]),
            ("recorded_execution_ids", [None]),
        ):
            state = dict(valid)
            state[field] = value
            invalid_states.append(state)
        missing = dict(valid)
        missing.pop("last_trade_ts")
        invalid_states.append(missing)

        for index, state in enumerate(invalid_states):
            with self.subTest(index=index):
                encoded = json.dumps(state, allow_nan=True)
                with open(self.risk_path, "w", encoding="utf-8") as stream:
                    stream.write(encoded)
                with self.assertRaisesRegex(ValueError, "invalid triangle paper risk state"):
                    simulate_triangle_paper(
                        self.triangle, self.books, fee_buy=0, fee_sell=0,
                        slippage_bps=0, execution_id=f"bad-risk-{index}",
                    )
                with open(self.risk_path, encoding="utf-8") as stream:
                    self.assertEqual(stream.read(), encoded)
                self.assertFalse(os.path.exists(self.ledger_path))

    def test_future_risk_timestamp_fails_closed(self):
        state = {
            "mode": "triangle-paper-risk",
            "day": "2026-12-14",
            "daily_pnl_toman": 0.0,
            "trade_count": 0,
            "last_trade_ts": 4102444800.0,
            "recorded_execution_ids": [],
        }
        with open(self.risk_path, "w", encoding="utf-8") as stream:
            json.dump(state, stream)
        with self.assertRaisesRegex(ValueError, "future triangle paper risk timestamp"):
            simulate_triangle_paper(
                self.triangle, self.books, fee_buy=0, fee_sell=0,
                slippage_bps=0, execution_id="future-risk",
            )
        self.assertFalse(os.path.exists(self.ledger_path))

    def test_restart_recovers_interrupted_three_leg_execution(self):
        from live.paper_ledger import PaperLedger

        original_apply = PaperLedger.apply_fill
        calls = {"count": 0}

        def interrupt_once(ledger, order_id, quantity, price):
            calls["count"] += 1
            if calls["count"] == 2:
                raise RuntimeError("simulated process interruption")
            return original_apply(ledger, order_id, quantity, price)

        with patch.object(PaperLedger, "apply_fill", new=interrupt_once):
            with self.assertRaisesRegex(RuntimeError, "simulated process interruption"):
                simulate_triangle_paper(
                    self.triangle, self.books, fee_buy=0, fee_sell=0,
                    slippage_bps=0, execution_id="restart-recovery",
                )

        interrupted = PaperLedger(self.ledger_path).reconcile()
        self.assertEqual(interrupted["filled"], 1)
        self.assertEqual(interrupted["open"], 1)

        # Recovery must finish an already-started paper cycle even if the
        # daily risk threshold was reached after the process interruption.
        with open(self.risk_path, "w", encoding="utf-8") as stream:
            json.dump({
                "mode": "triangle-paper-risk",
                "day": datetime.now(timezone.utc).date().isoformat(),
                "daily_pnl_toman": -1000.0,
                "trade_count": 1,
                "last_trade_ts": time.time(),
                "recorded_execution_ids": [],
            }, stream)
        with patch("live.triangle_paper.MAX_DAILY_LOSS_TOMAN", 1000.0):
            recovered = simulate_triangle_paper(
                self.triangle, self.books, fee_buy=0, fee_sell=0,
                slippage_bps=0, execution_id="restart-recovery",
            )
        self.assertTrue(recovered["executed"])
        self.assertTrue(recovered["reconciliation"]["ok"])
        self.assertEqual(recovered["reconciliation"]["filled"], 3)
        self.assertEqual(recovered["reconciliation"]["open"], 0)
        self.assertEqual(recovered["trade_count"], 2)


    def test_concurrent_distinct_executions_preserve_risk_counters(self):
        from concurrent.futures import ThreadPoolExecutor

        with patch("live.triangle_paper.COOLDOWN_SECONDS", 0):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(
                    lambda execution_id: simulate_triangle_paper(
                        self.triangle, self.books, fee_buy=0, fee_sell=0,
                        slippage_bps=0, execution_id=execution_id,
                    ),
                    ("parallel-run-a", "parallel-run-b"),
                ))

        self.assertTrue(all(result["executed"] for result in results))
        with open(self.risk_path, encoding="utf-8") as stream:
            risk = json.load(stream)
        self.assertEqual(risk["trade_count"], 2)
        self.assertEqual(len(risk["recorded_execution_ids"]), 2)
        self.assertAlmostEqual(
            risk["daily_pnl_toman"],
            sum(result["paper_pnl_toman"] for result in results),
        )


    def test_restart_recovers_after_second_leg_fill(self):
        from live.paper_ledger import PaperLedger

        original_apply = PaperLedger.apply_fill
        calls = {"count": 0}

        def interrupt_after_second_fill(ledger, order_id, quantity, price):
            calls["count"] += 1
            if calls["count"] == 3:
                raise RuntimeError("simulated interruption after second fill")
            return original_apply(ledger, order_id, quantity, price)

        with patch.object(PaperLedger, "apply_fill", new=interrupt_after_second_fill):
            with self.assertRaisesRegex(RuntimeError, "after second fill"):
                simulate_triangle_paper(
                    self.triangle, self.books, fee_buy=0, fee_sell=0,
                    slippage_bps=0, execution_id="restart-after-second-fill",
                )

        interrupted = PaperLedger(self.ledger_path).reconcile()
        self.assertEqual(interrupted["filled"], 2)
        self.assertEqual(interrupted["open"], 1)

        recovered = simulate_triangle_paper(
            self.triangle, self.books, fee_buy=0, fee_sell=0,
            slippage_bps=0, execution_id="restart-after-second-fill",
        )
        self.assertTrue(recovered["executed"])
        self.assertTrue(recovered["reconciliation"]["ok"])
        self.assertEqual(recovered["reconciliation"]["filled"], 3)
        self.assertEqual(recovered["reconciliation"]["open"], 0)
        self.assertEqual(recovered["trade_count"], 1)

        with open(self.risk_path, encoding="utf-8") as stream:
            risk = json.load(stream)
        self.assertEqual(risk["trade_count"], 1)
        self.assertEqual(len(risk["recorded_execution_ids"]), 1)
        self.assertAlmostEqual(risk["daily_pnl_toman"], recovered["paper_pnl_toman"])

    def test_crash_after_all_fills_before_risk_commit_recovers_pnl_once(self):
        from live.paper_ledger import PaperLedger

        with patch("live.triangle_paper._atomic_json", side_effect=RuntimeError("risk commit interrupted")):
            with self.assertRaisesRegex(RuntimeError, "risk commit interrupted"):
                simulate_triangle_paper(
                    self.triangle, self.books, fee_buy=0, fee_sell=0,
                    slippage_bps=0, execution_id="crash-after-third-leg",
                )

        ledger = PaperLedger(self.ledger_path)
        reconciled = ledger.reconcile()
        self.assertTrue(reconciled["ok"])
        self.assertEqual(reconciled["filled"], 3)

        recovered = simulate_triangle_paper(
            self.triangle, self.books, fee_buy=0, fee_sell=0,
            slippage_bps=0, execution_id="crash-after-third-leg",
        )
        self.assertTrue(recovered["executed"])
        self.assertTrue(recovered["duplicate"])
        self.assertEqual(recovered["trade_count"], 1)
        with open(self.risk_path, encoding="utf-8") as stream:
            risk = json.load(stream)
        self.assertEqual(risk["trade_count"], 1)
        self.assertAlmostEqual(risk["daily_pnl_toman"], recovered["paper_pnl_toman"])

        retried = simulate_triangle_paper(
            self.triangle, self.books, fee_buy=0, fee_sell=0,
            slippage_bps=0, execution_id="crash-after-third-leg",
        )
        self.assertTrue(retried["duplicate"])
        self.assertEqual(retried["trade_count"], 1)
        with open(self.risk_path, encoding="utf-8") as stream:
            self.assertEqual(json.load(stream)["trade_count"], 1)

    def test_concurrent_same_execution_id_is_idempotent_across_processes(self):
        context = multiprocessing.get_context("spawn")
        start_event = context.Event()
        result_queue = context.Queue()
        processes = [
            context.Process(
                target=_triangle_paper_process_worker,
                args=(self.triangle, self.books, "same-concurrent-run", start_event, result_queue),
            )
            for _ in range(2)
        ]
        for process in processes:
            process.start()
        start_event.set()

        results = []
        try:
            for _ in processes:
                results.append(result_queue.get(timeout=30))
        finally:
            for process in processes:
                process.join(timeout=30)
                if process.is_alive():
                    process.terminate()
                    process.join(timeout=5)
            result_queue.close()

        self.assertTrue(all(process.exitcode == 0 for process in processes))
        self.assertTrue(all(item["ok"] for item in results), results)
        executions = [item["result"] for item in results]
        self.assertTrue(all(item["executed"] for item in executions))
        self.assertEqual(executions[0]["order_ids"], executions[1]["order_ids"])
        self.assertEqual(sum(bool(item["duplicate"]) for item in executions), 1)
        with open(self.risk_path, encoding="utf-8") as stream:
            risk = json.load(stream)
        self.assertEqual(risk["trade_count"], 1)
        self.assertEqual(len(risk["recorded_execution_ids"]), 1)
        self.assertAlmostEqual(risk["daily_pnl_toman"], executions[0]["paper_pnl_toman"])


    def test_nobitex_quote_market_taker_fees_are_applied_per_leg(self):
        # Nobitex base-tier taker fees: 0.13% on USDT quote markets
        # and 0.25% on Toman quote markets. Fees are charged in the
        # asset received by each leg.
        usdt_buy, btc_received = _leg_fill(
            100.0, "USDT", "BTC", "BTCUSDT",
            {"asks": [["10", "100"]], "bids": [["9.9", "100"]]},
            0.0025, 0.0025, 0,
            {"USDT": (0.0013, 0.0013), "TMN": (0.0025, 0.0025)},
        )
        self.assertEqual(usdt_buy["fee_asset"], "BTC")
        self.assertAlmostEqual(usdt_buy["fee_rate"], 0.0013)
        self.assertAlmostEqual(usdt_buy["fee_amount"], 10.0 * 0.0013)
        self.assertAlmostEqual(btc_received, 10.0 * (1.0 - 0.0013))

        toman_sell, toman_received = _leg_fill(
            1.0, "BTC", "TMN", "BTCTMN",
            {"bids": [["100", "100"]], "asks": [["101", "100"]]},
            0.0025, 0.0025, 0,
            {"USDT": (0.0013, 0.0013), "TMN": (0.0025, 0.0025)},
        )
        self.assertEqual(toman_sell["fee_asset"], "TMN")
        self.assertAlmostEqual(toman_sell["fee_rate"], 0.0025)
        self.assertAlmostEqual(toman_sell["fee_amount"], 100.0 * 0.0025)
        self.assertAlmostEqual(toman_received, 100.0 * (1.0 - 0.0025))


if __name__ == "__main__":
    unittest.main()
