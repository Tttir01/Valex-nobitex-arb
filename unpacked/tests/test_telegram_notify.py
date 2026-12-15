import io
import json
import urllib.error
from unittest.mock import patch

import pytest

from live import telegram_notify


def _http_error(code, body=b"{}"):
    return urllib.error.HTTPError(
        "https://api.telegram.org/botTOKEN/sendMessage",
        code,
        "error",
        {"Retry-After": "1"},
        io.BytesIO(body),
    )


def test_send_message_retries_explicit_telegram_429_then_succeeds(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    success = io.BytesIO(json.dumps({"ok": True, "result": {}}).encode())
    responses = [_http_error(429, b'{"parameters":{"retry_after":1}}'), success]

    with patch.object(telegram_notify.urllib.request, "urlopen", side_effect=responses) as urlopen, \
         patch.object(telegram_notify.time, "sleep") as sleep:
        telegram_notify.send_message("test")

    assert urlopen.call_count == 2
    sleep.assert_called_once_with(1)


def test_send_message_does_not_retry_ambiguous_timeout(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")

    with patch.object(
        telegram_notify.urllib.request,
        "urlopen",
        side_effect=TimeoutError("read timed out"),
    ) as urlopen:
        with pytest.raises(RuntimeError, match="delivery status may be unknown"):
            telegram_notify.send_message("test")

    urlopen.assert_called_once()


def test_send_message_does_not_retry_http_500(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")

    with patch.object(
        telegram_notify.urllib.request, "urlopen", side_effect=_http_error(500)
    ) as urlopen:
        with pytest.raises(RuntimeError, match="HTTP 500"):
            telegram_notify.send_message("test")

    urlopen.assert_called_once()
