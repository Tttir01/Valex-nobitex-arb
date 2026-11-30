"""Integration tests for the scanner-to-paper-ledger path; no network calls."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from live.cycle import ArbitrageOpportunity, execute_opportunity
from live.paper_ledger import PaperLedger


class AllowRisk:
    def can_trade(self):
        return True, "ok"


class PaperExecutionIntegrationTests(unittest.TestCase):
    def test_paired_fill_and_retry_are_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.json"
            opp = ArbitrageOpportunity("BTCUSDT", "wallex", "nobitex",
                                       100.0, 101.0, 0.6)
            with patch.dict("os.environ", {"PAPER_LEDGER_PATH": str(path)}):
                first = execute_opportunity(opp, live=False, risk=AllowRisk(), amount_usdt=20)
                second = execute_opportunity(opp, live=False, risk=AllowRisk(), amount_usdt=20)
            self.assertTrue(first["executed"])
            self.assertTrue(first["paper"])
            self.assertEqual(first["buy_order_id"], second["buy_order_id"])
            self.assertEqual(first["sell_order_id"], second["sell_order_id"])
            ledger = PaperLedger(path)
            orders = ledger.list_orders()
            self.assertEqual(len(orders), 2)
            self.assertTrue(all(x.status == "filled" for x in orders))
            self.assertTrue(ledger.reconcile()["ok"])

    def test_live_request_is_blocked_without_ledger_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.json"
            opp = ArbitrageOpportunity("BTCUSDT", "wallex", "nobitex",
                                       100.0, 101.0, 0.6)
            with patch.dict("os.environ", {"PAPER_LEDGER_PATH": str(path)}):
                result = execute_opportunity(opp, live=True, risk=AllowRisk(), amount_usdt=20)
            self.assertFalse(result["executed"])
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
