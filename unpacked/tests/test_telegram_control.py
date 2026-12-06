"""Tests for the Telegram inline control worker; no Telegram network calls."""
import unittest
from unittest.mock import patch, MagicMock

from live import telegram_control as control


class TelegramControlTests(unittest.TestCase):
    def test_keyboard_contains_paper_real_and_emergency_controls(self):
        keyboard = control.control_keyboard()["inline_keyboard"]
        callbacks = {
            button["callback_data"]
            for row in keyboard
            for button in row
        }
        self.assertTrue({"status", "scan", "paper_scan", "live_request", "stop", "menu"} <= callbacks)

    def test_only_configured_chat_is_authorized(self):
        with patch.dict("os.environ", {"TELEGRAM_CHAT_ID": "12345"}):
            self.assertTrue(control._authorized(12345))
            self.assertFalse(control._authorized(54321))
        with patch.dict("os.environ", {"TELEGRAM_CHAT_ID": ""}):
            self.assertFalse(control._authorized(12345))

    def test_status_always_reports_live_trading_locked(self):
        with patch.dict("os.environ", {
            "PAPER_MODE": "true",
            "WALLEX_API_KEY": "configured",
            "NOBITEX_API_KEY": "configured",
        }):
            text = control._status_text()
        self.assertIn("حالت شبیه‌سازی: فعال", text)
        self.assertIn("معامله واقعی: 🔒 قفل", text)

    def test_live_request_never_calls_exchange_order_api(self):
        callback = {"id": "cb-1", "data": "live_request"}
        with patch.object(control, "_api") as api, patch.object(control, "_send") as send:
            control._handle_callback(callback, "12345")
        api.assert_called_once_with("answerCallbackQuery", {"callback_query_id": "cb-1"}, timeout=10)
        message = send.call_args.args[1]
        self.assertIn("قابل فعال‌سازی نیست", message)
        self.assertIn("اعتبارسنجی", message)

    def test_scan_is_started_in_paper_only_environment(self):
        fake_process = MagicMock()
        fake_process.poll.return_value = None
        fake_process.pid = 777
        with patch.object(control.subprocess, "Popen", return_value=fake_process) as popen:
            control._scan_process = None
            try:
                message = control._start_scan()
            finally:
                control._scan_process = None
        self.assertIn("هیچ سفارش واقعی", message)
        env = popen.call_args.kwargs["env"]
        self.assertEqual(env["PAPER_MODE"], "true")
        self.assertEqual(env["ENABLE_LIVE_TRADING"], "false")
        self.assertEqual(env["PUBLIC_SCAN_ONLY"], "false")


if __name__ == "__main__":
    unittest.main(verbosity=2)
