"""Minimal Telegram Bot API notifier. Never logs the bot token."""
from __future__ import annotations
import json, os, time, urllib.error, urllib.request


def send_message(text: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Telegram is not configured: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
    if not text or len(text) > 4000:
        raise ValueError("Telegram message must contain 1..4000 characters")
    try:
        timeout = max(1, min(60, int(os.getenv("TELEGRAM_HTTP_TIMEOUT", "15"))))
    except (TypeError, ValueError, OverflowError):
        timeout = 15
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text, "disable_web_page_preview": True}).encode("utf-8")
    request = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    # Retry only explicit HTTP 429 responses. Ambiguous network failures are never retried.
    send_started = time.monotonic()
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
            if not result.get("ok"):
                description = str(result.get("description", "unknown Telegram API error"))[:160]
                raise RuntimeError(f"Telegram rejected the message: {description}")
            return
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == 2:
                raise RuntimeError(f"Telegram API returned HTTP {exc.code}") from None
            retry_after = 1
            try:
                error_body = json.loads(exc.read().decode("utf-8"))
                retry_after = int(error_body.get("parameters", {}).get("retry_after", 1))
            except (ValueError, TypeError, AttributeError):
                pass
            # Telegram's retry_after is authoritative. Do not truncate it to
            # five seconds: doing so can trigger another 429 and lose the report.
            time.sleep(max(retry_after, 1))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            elapsed = max(0.0, time.monotonic() - send_started)
            reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
            reason_type = type(reason).__name__
            raise RuntimeError(
                "Telegram connection failed or timed out; "
                f"reason_type={reason_type} elapsed_seconds={elapsed:.2f}; "
                "delivery status may be unknown; not retried to avoid duplicate messages"
            ) from None


def main() -> int:
    send_message("✅ اتصال ربات آربیتراژ والکس و نوبیتکس برقرار شد.\nحالت فعلی: فقط پایش و شبیه‌سازی؛ معامله واقعی غیرفعال است.")
    print("Telegram test message sent successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
