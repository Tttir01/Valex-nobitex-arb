"""Unit tests for atomic PostgreSQL three-leg triangle PAPER persistence."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from live.triangle_paper_store_postgres import PostgresTrianglePaperStore


class FakeDatabase:
    def __init__(self, *, existing=None, risk=None, pair_count=0):
        self.existing = existing or []
        self.risk = risk or {
            "day": datetime.now(timezone.utc).date(),
            "daily_pnl_toman": 0,
            "trade_count": 0,
            "last_trade_ts": None,
            "recorded_execution_ids": [],
        }
        self.pair_count = pair_count
        self.statements = []
        self._one = None
        self._all = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query, params=None):
        self.statements.append((query, params))
        if "select * from private.paper_risk_state" in query:
            self._one = self.risk
        elif "select leg_index,status from private.paper_triangle_legs" in query:
            self._all = self.existing
        elif "select count(*)::int as n from private.paper_orders" in query:
            self._one = {"n": self.pair_count}
        else:
            self._one = None
        return self

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._all


def sample_legs():
    return [
        {"market": "USDTTMN", "side": "buy", "quantity": 10, "price": 100,
         "fee_rate": 0.0025, "fee_amount": 0.025, "fee_asset": "USDT"},
        {"market": "BTCUSDT", "side": "buy", "quantity": 0.1, "price": 10,
         "fee_rate": 0.0013, "fee_amount": 0.00013, "fee_asset": "BTC"},
        {"market": "BTCTMN", "side": "sell", "quantity": 0.1, "price": 1100,
         "fee_rate": 0.0025, "fee_amount": 0.275, "fee_asset": "TMN"},
    ]


class TrianglePostgresStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = PostgresTrianglePaperStore.__new__(PostgresTrianglePaperStore)
        self.store.dsn = "postgresql://unused"
        self.db = FakeDatabase()
        self.connection = patch.object(self.store, "_connect", return_value=self.db)
        self.connection.start()
        self.addCleanup(self.connection.stop)

    def call_store(self, **overrides):
        args = {
            "execution_id": "triangle-fixture-1",
            "exchange": "wallex",
            "legs": sample_legs(),
            "start_toman": 1000,
            "final_toman": 1050,
            "max_daily_loss": 50000,
            "cooldown_seconds": 60,
        }
        args.update(overrides)
        return self.store.record_triangle(**args)

    def test_commits_exactly_three_filled_legs_and_risk_in_one_transaction(self):
        result = self.call_store()
        inserts = [q for q, _ in self.db.statements
                   if "insert into private.paper_triangle_legs" in q]
        risk_updates = [q for q, _ in self.db.statements
                        if "update private.paper_risk_state" in q]
        self.assertTrue(result["executed"])
        self.assertEqual(len(result["order_ids"]), 3)
        self.assertEqual(result["reconciliation"]["filled"], 3)
        self.assertEqual(len(inserts), 3)
        self.assertEqual(len(risk_updates), 1)
        self.assertTrue(any("paper_triangle_recorded" in q for q, _ in self.db.statements))

    def test_projected_daily_loss_blocks_before_any_leg_insert(self):
        self.db.risk["daily_pnl_toman"] = -900
        result = self.call_store(final_toman=800, max_daily_loss=1000)
        self.assertFalse(result["executed"])
        self.assertEqual(result["error"], "TRIANGLE_PAPER_PROJECTED_DAILY_LOSS_LIMIT")
        self.assertFalse(any("insert into private.paper_triangle_legs" in q
                             for q, _ in self.db.statements))
        self.assertFalse(any("update private.paper_risk_state" in q
                             for q, _ in self.db.statements))

    def test_fully_filled_replay_is_idempotent(self):
        self.db.existing = [
            {"leg_index": 1, "status": "filled"},
            {"leg_index": 2, "status": "filled"},
            {"leg_index": 3, "status": "filled"},
        ]
        self.db.risk["recorded_execution_ids"] = ["triangle-fixture-1"]
        result = self.call_store()
        self.assertTrue(result["executed"])
        self.assertTrue(result["duplicate"])
        self.assertFalse(any("insert into private.paper_triangle_legs" in q
                             for q, _ in self.db.statements))
        self.assertTrue(any("paper_triangle_replayed" in q for q, _ in self.db.statements))

    def test_incomplete_execution_is_quarantined(self):
        self.db.existing = [{"leg_index": 1, "status": "filled"}]
        with self.assertRaisesRegex(RuntimeError, "PAPER_TRIANGLE_INCOMPLETE_QUARANTINED"):
            self.call_store()
        self.assertFalse(any("insert into private.paper_triangle_legs" in q
                             for q, _ in self.db.statements))

    def test_cross_journal_execution_id_collision_fails_closed(self):
        self.db.pair_count = 2
        with self.assertRaisesRegex(RuntimeError, "PAPER_TRIANGLE_EXECUTION_ID_COLLISION"):
            self.call_store()
        self.assertFalse(any("insert into private.paper_triangle_legs" in q
                             for q, _ in self.db.statements))

    def test_recent_trade_cooldown_blocks_before_any_leg_insert(self):
        self.db.risk["last_trade_ts"] = datetime.now(timezone.utc)
        result = self.call_store(cooldown_seconds=60)
        self.assertFalse(result["executed"])
        self.assertIn("TRIANGLE_PAPER_COOLDOWN", result["error"])
        self.assertFalse(any("insert into private.paper_triangle_legs" in q
                             for q, _ in self.db.statements))

    def test_existing_triangle_without_same_day_risk_entry_is_quarantined(self):
        self.db.existing = [
            {"leg_index": 1, "status": "filled"},
            {"leg_index": 2, "status": "filled"},
            {"leg_index": 3, "status": "filled"},
        ]
        with self.assertRaisesRegex(RuntimeError, "PAPER_TRIANGLE_RISK_LEDGER_MISMATCH"):
            self.call_store()
        self.assertFalse(any("insert into private.paper_triangle_legs" in q
                             for q, _ in self.db.statements))

    def test_requires_exactly_three_legs(self):
        with self.assertRaisesRegex(ValueError, "exactly three"):
            self.call_store(legs=sample_legs()[:2])


if __name__ == "__main__":
    unittest.main(verbosity=2)
