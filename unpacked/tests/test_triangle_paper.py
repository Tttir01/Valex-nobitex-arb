import json
import os
import tempfile
import unittest
from unittest.mock import patch

from live.single_exchange import find_toman_triangles
from live.triangle_paper import simulate_triangle_paper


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

        recovered = simulate_triangle_paper(
            self.triangle, self.books, fee_buy=0, fee_sell=0,
            slippage_bps=0, execution_id="restart-recovery",
        )
        self.assertTrue(recovered["executed"])
        self.assertTrue(recovered["reconciliation"]["ok"])
        self.assertEqual(recovered["reconciliation"]["filled"], 3)
        self.assertEqual(recovered["reconciliation"]["open"], 0)
        self.assertEqual(recovered["trade_count"], 1)


if __name__ == "__main__":
    unittest.main()
