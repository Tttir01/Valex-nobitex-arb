"""Tests for the Telegram inline control worker; no Telegram network calls."""
import unittest
from unittest.mock import patch, MagicMock

from live import telegram_control as control


class TelegramControlTests(unittest.TestCase):
    def test_keyboard_is_persistent_bottom_reply_keyboard(self):
        keyboard = control.control_keyboard()
        self.assertTrue(keyboard["is_persistent"])
        self.assertFalse(keyboard["one_time_keyboard"])
        self.assertTrue(keyboard["resize_keyboard"])
        labels = {
            button["text"]
            for row in keyboard["keyboard"]
            for button in row
        }
        self.assertTrue({
            "📊 وضعیت ربات", "🔄 اسکن فوری", "🧪 اجرای شبیه‌سازی",
            "📈 وضعیت حالت آزمایشی", "🔒 معامله واقعی (قفل)",
            "🛑 توقف اسکن", "🔃 منوی اصلی",
        } <= labels)

    def test_bottom_keyboard_buttons_route_to_existing_handlers(self):
        with patch.dict("os.environ", {
            "TELEGRAM_CHAT_ID": "12345",
            "TELEGRAM_OWNER_USER_ID": "67890",
        }), patch.object(control, "_send") as send, patch.object(control, "_start_scan", return_value="scan-started") as scan:
            update = {"message": {
                "chat": {"id": 12345, "type": "private"},
                "from": {"id": 67890},
                "text": "🧪 اجرای شبیه‌سازی",
            }}
            control._handle_update(update)
        scan.assert_called_once()
        self.assertEqual(send.call_args.args[1], "scan-started")

    def test_only_configured_owner_in_private_chat_is_authorized(self):
        with patch.dict("os.environ", {
            "TELEGRAM_CHAT_ID": "12345",
            "TELEGRAM_OWNER_USER_ID": "67890",
        }):
            self.assertTrue(control._authorized(12345, 67890, "private"))
            self.assertFalse(control._authorized(54321, 67890, "private"))
            self.assertFalse(control._authorized(12345, 99999, "private"))
            self.assertFalse(control._authorized(12345, 67890, "group"))
            self.assertFalse(control._authorized(12345, 67890, "supergroup"))

    def test_missing_owner_allowlist_denies_everyone(self):
        with patch.dict("os.environ", {
            "TELEGRAM_CHAT_ID": "12345",
            "TELEGRAM_OWNER_USER_ID": "",
        }):
            self.assertFalse(control._authorized(12345, 67890, "private"))

    def test_myid_only_reveals_callers_own_ids_and_grants_no_menu(self):
        update = {"message": {
            "chat": {"id": 222, "type": "private"},
            "from": {"id": 333},
            "text": "/myid",
        }}
        with patch.object(control, "_send") as send:
            control._handle_update(update)
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0], 222)
        self.assertIn("222", send.call_args.args[1])
        self.assertIn("333", send.call_args.args[1])
        self.assertFalse(send.call_args.kwargs["with_menu"])

    def test_unauthorized_message_cannot_trigger_scan_or_receive_panel(self):
        update = {"message": {
            "chat": {"id": 54321, "type": "private"},
            "from": {"id": 54321},
            "text": "/scan",
        }}
        with patch.dict("os.environ", {
            "TELEGRAM_CHAT_ID": "12345",
            "TELEGRAM_OWNER_USER_ID": "67890",
        }), patch.object(control, "_send") as send, patch.object(control, "_start_scan") as scan:
            control._handle_update(update)
        send.assert_not_called()
        scan.assert_not_called()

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
