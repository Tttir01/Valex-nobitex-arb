"""Minimal Telegram Bot API notifier. Never logs the bot token."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any


def send_message(text: str, reply_markup: dict[str, Any] | None = None) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Telegram is not configured: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
    if not text or len(text) > 4000:
        raise ValueError("Telegram message must contain 1..4000 characters")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    # Retry only transient transport/server failures. Permanent 4xx errors fail
    # immediately. A timeout can occur after Telegram accepted a message, so
    # retries are bounded to limit the possibility of a duplicate notification.
    max_attempts = 3
    for attempt in range(max_attempts):
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                result = json.loads(response.read().decode("utf-8"))
            if not result.get("ok"):
                description = str(result.get("description", "unknown Telegram API error"))[:160]
                raise RuntimeError(f"Telegram rejected the message: {description}")
            return
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == max_attempts - 1:
                raise RuntimeError(f"Telegram API returned HTTP {exc.code}") from None
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            try:
                delay = min(5.0, max(0.0, float(retry_after))) if retry_after else 2 ** attempt
            except (TypeError, ValueError):
                delay = 2 ** attempt
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError):
            if attempt == max_attempts - 1:
                raise RuntimeError("Telegram connection failed or timed out after 3 attempts") from None
            time.sleep(2 ** attempt)


def main() -> int:
    send_message("✅ اتصال ربات آربیتراژ والکس و نوبیتکس برقرار شد.\nحالت فعلی: فقط پایش و شبیه‌سازی؛ معامله واقعی غیرفعال است.")
    print("Telegram test message sent successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
