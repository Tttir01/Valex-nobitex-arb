import io
import json
import os
import unittest
import urllib.error
from unittest.mock import patch

from live import telegram_notify


def _http_error(code, body=b"{}"):
    return urllib.error.HTTPError(
        "https://api.telegram.org/botTOKEN/sendMessage",
        code,
        "error",
        {"Retry-After": "1"},
        io.BytesIO(body),
    )


class TelegramNotifyRetryTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "TELEGRAM_BOT_TOKEN": "test-token",
            "TELEGRAM_CHAT_ID": "123",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_retries_explicit_telegram_429_then_succeeds(self):
        success = io.BytesIO(json.dumps({"ok": True, "result": {}}).encode())
        responses = [_http_error(429, b'{"parameters":{"retry_after":1}}'), success]
        with (
            patch.object(telegram_notify.urllib.request, "urlopen", side_effect=responses) as urlopen,
            patch.object(telegram_notify.time, "sleep") as sleep,
        ):
            telegram_notify.send_message("test")
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 15)
        sleep.assert_called_once_with(1)

    def test_honors_telegram_retry_after_without_truncating(self):
        success = io.BytesIO(json.dumps({"ok": True, "result": {}}).encode())
        responses = [
            _http_error(429, b'{"parameters":{"retry_after":9}}'),
            success,
        ]
        with (
            patch.object(telegram_notify.urllib.request, "urlopen", side_effect=responses) as urlopen,
            patch.object(telegram_notify.time, "sleep") as sleep,
        ):
            telegram_notify.send_message("test")
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(9)

    def test_uses_dedicated_bounded_telegram_timeout(self):
        success = io.BytesIO(json.dumps({"ok": True, "result": {}}).encode())
        with patch.dict(os.environ, {"TELEGRAM_HTTP_TIMEOUT": "30"}):
            with patch.object(telegram_notify.urllib.request, "urlopen", return_value=success) as urlopen:
                telegram_notify.send_message("test")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 30)

    def test_invalid_telegram_timeout_falls_back_to_default(self):
        success = io.BytesIO(json.dumps({"ok": True, "result": {}}).encode())
        with patch.dict(os.environ, {"TELEGRAM_HTTP_TIMEOUT": "not-a-number"}):
            with patch.object(telegram_notify.urllib.request, "urlopen", return_value=success) as urlopen:
                telegram_notify.send_message("test")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 15)

    def test_does_not_retry_ambiguous_timeout(self):
        with patch.object(
            telegram_notify.urllib.request, "urlopen",
            side_effect=TimeoutError("read timed out"),
        ) as urlopen:
            with self.assertRaisesRegex(RuntimeError, "reason_type=TimeoutError.*delivery status may be unknown"):
                telegram_notify.send_message("test")
        urlopen.assert_called_once()

    def test_reports_direct_connection_reset_without_retry(self):
        with patch.object(
            telegram_notify.urllib.request, "urlopen",
            side_effect=ConnectionResetError("connection reset by peer"),
        ) as urlopen:
            with self.assertRaisesRegex(RuntimeError, "reason_type=ConnectionResetError.*delivery status may be unknown"):
                telegram_notify.send_message("test")
        urlopen.assert_called_once()

    def test_does_not_retry_http_500(self):
        with patch.object(
            telegram_notify.urllib.request, "urlopen", side_effect=_http_error(500)
        ) as urlopen:
            with self.assertRaisesRegex(RuntimeError, "HTTP 500"):
                telegram_notify.send_message("test")
        urlopen.assert_called_once()


if __name__ == "__main__":
    unittest.main()
