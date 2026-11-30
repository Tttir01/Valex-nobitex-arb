"""Persistence and daily-loss stop tests; no network calls."""
import tempfile
import unittest
from pathlib import Path
from live.risk import RiskManager


class PersistentRiskTests(unittest.TestCase):
    def test_daily_pnl_and_trade_count_survive_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            first = RiskManager(max_daily_loss=5, cooldown_s=0, state_path=path)
            first.on_trade_opened()
            first.on_trade_closed(-1.25)
            second = RiskManager(max_daily_loss=5, cooldown_s=0, state_path=path)
            self.assertAlmostEqual(second.state.daily_pnl, -1.25)
            self.assertEqual(second.state.trade_count, 1)
            self.assertTrue(second.can_trade()[0])

    def test_loss_cap_stops_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            first = RiskManager(max_daily_loss=5, cooldown_s=0, state_path=path)
            first.on_trade_opened()
            first.on_trade_closed(-5.1)
            second = RiskManager(max_daily_loss=5, cooldown_s=0, state_path=path)
            allowed, reason = second.can_trade()
            self.assertFalse(allowed)
            self.assertIn("daily loss cap hit", reason)
            self.assertTrue(second.state.stopped)

    def test_new_utc_day_resets_daily_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            first = RiskManager(max_daily_loss=5, cooldown_s=0, state_path=path)
            first.on_trade_opened()
            first.on_trade_closed(-2)
            payload = path.read_text(encoding="utf-8").replace(first.state.day, "2000-01-01")
            path.write_text(payload, encoding="utf-8")
            second = RiskManager(max_daily_loss=5, cooldown_s=0, state_path=path)
            self.assertEqual(second.state.daily_pnl, 0)
            self.assertEqual(second.state.trade_count, 0)
            self.assertFalse(second.state.stopped)


if __name__ == "__main__":
    unittest.main(verbosity=2)
