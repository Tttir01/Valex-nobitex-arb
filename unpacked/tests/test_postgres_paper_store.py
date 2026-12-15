"""Unit tests for fail-closed routing to the durable paper store."""
import unittest
from unittest.mock import patch

from live.cycle import ArbitrageOpportunity, execute_fiat_paper_opportunity


class PostgresPaperRoutingTests(unittest.TestCase):
    def test_missing_required_database_blocks_without_local_fallback(self):
        opp = ArbitrageOpportunity("BTC TMN".replace(" ", ""), "wallex", "nobitex",
                                   100.0, 101.0, 0.0, quote_currency="TOMAN")
        with patch.dict("os.environ", {
            "PAPER_DB_REQUIRED": "true",
            "SUPABASE_DB_URL": "",
            "FIAT_PAPER_LEDGER_PATH": "/tmp/should-not-be-created-paper-ledger.json",
        }, clear=False):
            result = execute_fiat_paper_opportunity(opp, 2000.0, execution_id="db-required-test")
        self.assertFalse(result["executed"])
        self.assertIn("SUPABASE_DB_URL", result["error"])

    def test_projected_daily_loss_limit_blocks_pair_before_inserts(self):
        from datetime import datetime, timezone
        from live.paper_store_postgres import PostgresFiatPaperStore

        today = datetime.now(timezone.utc).date()
        class Cursor:
            def __init__(self):
                self.statements = []
                self.row = None
            def execute(self, query, params=None):
                self.statements.append(query)
                if "select * from private.paper_risk_state" in query:
                    self.row = {
                        "day": today,
                        "daily_pnl_toman": -900.0,
                        "trade_count": 4,
                        "last_trade_ts": None,
                    }
                elif "select count(*)::int as n from private.paper_orders" in query:
                    self.row = {"n": 0}
                else:
                    self.row = None
                return self
            def fetchone(self):
                return self.row
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        db = Cursor()
        store = PostgresFiatPaperStore("postgresql://unused")
        with patch.object(store, "_connect", return_value=db):
            result = store.record_pair(
                execution_id="projected-loss-test", symbol="BTC TMN",
                buy_exchange="nobitex", sell_exchange="wallex",
                quantity=1.0, buy_price=100.0, sell_price=99.0,
                buy_cost=100.0, sell_proceeds=99.0, gross=-1.0,
                fees=0.0, slippage_cost=0.0, transfer_cost=0.0,
                net=-100.0, max_daily_loss=1000.0, cooldown_seconds=30,
            )

        self.assertFalse(result["executed"])
        self.assertIn("FIAT_PAPER_PROJECTED_DAILY_LOSS_LIMIT", result["error"])
        self.assertFalse(any("insert into private.paper_orders" in q for q in db.statements))
        self.assertFalse(any("update private.paper_risk_state" in q for q in db.statements))


if __name__ == "__main__":
    unittest.main(verbosity=2)
