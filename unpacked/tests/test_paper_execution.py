"""Integration tests for the scanner-to-paper-ledger path; no network calls."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from live.cycle import ArbitrageOpportunity, execute_opportunity, execute_fiat_paper_opportunity
from live.paper_ledger import PaperLedger


class AllowRisk:
    def __init__(self):
        self.daily_pnl = 0.0
        self.trade_count = 0
        self.opened_count = 0
        self.state = type("State", (), {"daily_pnl": 0.0, "trade_count": 0})()

    def can_trade(self):
        return True, "ok"

    def on_trade_opened(self):
        self.opened_count += 1

    def on_trade_closed(self, pnl):
        self.daily_pnl += float(pnl)
        self.trade_count += 1
        self.state.daily_pnl += float(pnl)
        self.state.trade_count += 1


class PaperExecutionIntegrationTests(unittest.TestCase):
    def test_paired_fill_and_retry_are_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.json"
            opp = ArbitrageOpportunity("BTCUSDT", "wallex", "nobitex",
                                       100.0, 101.0, 0.6)
            risk = AllowRisk()
            with patch.dict("os.environ", {"PAPER_LEDGER_PATH": str(path)}):
                first = execute_opportunity(opp, live=False, risk=risk, amount_usdt=20,
                                            execution_id="scan-1")
                second = execute_opportunity(opp, live=False, risk=risk, amount_usdt=20,
                                             execution_id="scan-1")
            self.assertTrue(first["executed"])
            self.assertTrue(first["paper"])
            self.assertAlmostEqual(first["gross_pnl_quote"], 0.2, places=8)
            self.assertAlmostEqual(first["fees_quote"], 0.1005, places=8)
            self.assertAlmostEqual(first["slippage_cost_quote"], 0.0804, places=8)
            self.assertAlmostEqual(first["transfer_cost_quote"], 0.0, places=8)
            self.assertAlmostEqual(first["paper_pnl_quote"], 0.0191, places=8)
            self.assertFalse(first["duplicate"])
            self.assertTrue(second["duplicate"])
            self.assertEqual(risk.opened_count, 1)
            self.assertEqual(risk.trade_count, 1)
            self.assertAlmostEqual(risk.daily_pnl, 0.0191, places=8)
            self.assertEqual(first["buy_order_id"], second["buy_order_id"])
            self.assertEqual(first["sell_order_id"], second["sell_order_id"])
            ledger = PaperLedger(path)
            orders = ledger.list_orders()
            self.assertEqual(len(orders), 2)
            self.assertTrue(all(x.status == "filled" for x in orders))
            self.assertTrue(ledger.reconcile()["ok"])


    def test_new_scan_cycle_allows_updated_vwap_prices(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.json"
            first_opp = ArbitrageOpportunity("BTCUSDT", "wallex", "nobitex",
                                             100.0, 101.0, 0.6)
            refreshed_opp = ArbitrageOpportunity("BTCUSDT", "wallex", "nobitex",
                                                  102.0, 103.0, 0.6)
            risk = AllowRisk()
            with patch.dict("os.environ", {"PAPER_LEDGER_PATH": str(path)}):
                first = execute_opportunity(first_opp, live=False, risk=risk,
                                             amount_usdt=20, execution_id="scan-1")
                second = execute_opportunity(refreshed_opp, live=False, risk=risk,
                                              amount_usdt=20, execution_id="scan-2")
            self.assertTrue(first["executed"])
            self.assertTrue(second["executed"])
            self.assertFalse(second["duplicate"])
            ledger = PaperLedger(path)
            self.assertEqual(len(ledger.list_orders()), 4)
            self.assertTrue(ledger.reconcile()["ok"])

    def test_toman_paper_slippage_matches_two_leg_scanner_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger_path = Path(tmp) / "fiat-ledger.json"
            risk_path = Path(tmp) / "fiat-risk.json"
            opp = ArbitrageOpportunity("BTC TMN".replace(" ", ""), "wallex", "nobitex",
                                       100.0, 101.0, 0.0, quote_currency="TOMAN")
            with patch.dict("os.environ", {
                "FIAT_PAPER_LEDGER_PATH": str(ledger_path),
                "FIAT_PAPER_RISK_STATE_PATH": str(risk_path),
                "SUPABASE_DB_URL": "",
            }):
                result = execute_fiat_paper_opportunity(opp, amount_toman=2000.0,
                                                        execution_id="fiat-scan-1")
            self.assertTrue(result["executed"])
            self.assertAlmostEqual(result["gross_pnl_toman"], 20.0, places=8)
            self.assertAlmostEqual(result["fees_toman"], 10.05, places=8)
            self.assertAlmostEqual(result["slippage_cost_toman"], 8.04, places=8)
            self.assertAlmostEqual(result["transfer_cost_toman"], 0.0, places=8)
            self.assertAlmostEqual(result["paper_pnl_toman"], 1.91, places=8)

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
