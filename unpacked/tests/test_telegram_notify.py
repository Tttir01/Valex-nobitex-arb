"""Tests for bounded retry behavior in the Telegram Bot API notifier."""
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from live.telegram_notify import send_message


class FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps({"ok": True, "result": {"message_id": 1}}).encode("utf-8")


class TelegramNotifyTests(unittest.TestCase):
    def test_retries_transient_transport_failure_then_succeeds(self):
        with patch.dict("os.environ", {
            "TELEGRAM_BOT_TOKEN": "test-token",
            "TELEGRAM_CHAT_ID": "test-chat",
        }), patch(
            "live.telegram_notify.urllib.request.urlopen",
            side_effect=[URLError("temporary network failure"), FakeResponse()],
        ) as urlopen, patch("live.telegram_notify.time.sleep") as sleep:
            send_message("test report")

        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_retries_rate_limit_using_retry_after(self):
        rate_limited = HTTPError(
            "https://api.telegram.org/test", 429, "Too Many Requests",
            {"Retry-After": "3"}, None,
        )
        with patch.dict("os.environ", {
            "TELEGRAM_BOT_TOKEN": "test-token",
            "TELEGRAM_CHAT_ID": "test-chat",
        }), patch(
            "live.telegram_notify.urllib.request.urlopen",
            side_effect=[rate_limited, FakeResponse()],
        ) as urlopen, patch("live.telegram_notify.time.sleep") as sleep:
            send_message("test report")

        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(3.0)

    def test_permanent_http_error_fails_without_retry(self):
        permanent = HTTPError(
            "https://api.telegram.org/test", 400, "Bad Request", {}, None,
        )
        with patch.dict("os.environ", {
            "TELEGRAM_BOT_TOKEN": "test-token",
            "TELEGRAM_CHAT_ID": "test-chat",
        }), patch(
            "live.telegram_notify.urllib.request.urlopen",
            side_effect=permanent,
        ) as urlopen:
            with self.assertRaisesRegex(RuntimeError, "HTTP 400"):
                send_message("test report")

        urlopen.assert_called_once()

    def test_missing_credentials_fail_before_network(self):
        with patch.dict("os.environ", {
            "TELEGRAM_BOT_TOKEN": "",
            "TELEGRAM_CHAT_ID": "",
        }), patch("live.telegram_notify.urllib.request.urlopen") as urlopen:
            with self.assertRaisesRegex(RuntimeError, "not configured"):
                send_message("test report")
        urlopen.assert_not_called()

    def test_inline_keyboard_is_included_in_message_payload(self):
        markup = {"inline_keyboard": [[{"text": "Status", "callback_data": "status"}]]}
        with patch.dict("os.environ", {
            "TELEGRAM_BOT_TOKEN": "test-token",
            "TELEGRAM_CHAT_ID": "test-chat",
        }), patch(
            "live.telegram_notify.urllib.request.urlopen",
            return_value=FakeResponse(),
        ) as urlopen:
            send_message("scan report", reply_markup=markup)

        request = urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["reply_markup"], markup)
        self.assertEqual(payload["chat_id"], "test-chat")


if __name__ == "__main__":
    unittest.main(verbosity=2)
