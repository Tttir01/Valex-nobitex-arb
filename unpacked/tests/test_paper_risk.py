"""Persistence and daily-loss stop tests; no network calls."""
import multiprocessing
import tempfile
import unittest
from pathlib import Path
from live.risk import RiskManager


def _record_losses(path, count):
    manager = RiskManager(max_daily_loss=1000, cooldown_s=0, state_path=path)
    for _ in range(count):
        manager.on_trade_closed(-0.25)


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

    def test_daily_pnl_updates_are_serialized_across_processes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "risk.json")
            ctx = multiprocessing.get_context("spawn")
            workers = [ctx.Process(target=_record_losses, args=(path, 5)) for _ in range(4)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(20)
                self.assertEqual(worker.exitcode, 0)
            final = RiskManager(max_daily_loss=1000, cooldown_s=0, state_path=path)
            self.assertAlmostEqual(final.state.daily_pnl, -5.0)
            self.assertEqual(final.state.trade_count, 20)


    def test_active_orders_survive_restart_and_enforce_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            first = RiskManager(max_concurrent=2, cooldown_s=0, state_path=path)
            first.on_trade_opened()
            second = RiskManager(max_concurrent=2, cooldown_s=0, state_path=path)
            self.assertEqual(second.state.active_orders, 1)
            second.on_trade_opened()
            third = RiskManager(max_concurrent=2, cooldown_s=0, state_path=path)
            self.assertEqual(third.state.active_orders, 2)
            with self.assertRaisesRegex(RuntimeError, "max concurrent orders"):
                third.on_trade_opened()
            third.on_trade_closed(0.1)
            fourth = RiskManager(max_concurrent=2, cooldown_s=0, state_path=path)
            self.assertEqual(fourth.state.active_orders, 1)

    def test_invalid_active_order_count_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "risk.json"
            manager = RiskManager(max_concurrent=2, cooldown_s=0, state_path=path)
            manager.on_trade_opened()
            payload = path.read_text(encoding="utf-8").replace('"active_orders": 1', '"active_orders": -1')
            path.write_text(payload, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Invalid persisted risk state"):
                RiskManager(max_concurrent=2, cooldown_s=0, state_path=path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
