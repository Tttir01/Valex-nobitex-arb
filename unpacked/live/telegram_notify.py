"""Minimal Telegram Bot API notifier. Never logs the bot token."""
from __future__ import annotations
import json, os, urllib.error, urllib.request

def send_message(text: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Telegram is not configured: set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
    if not text or len(text) > 4000:
        raise ValueError("Telegram message must contain 1..4000 characters")
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text, "disable_web_page_preview": True}).encode("utf-8")
    request = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Telegram API returned HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError):
        raise RuntimeError("Telegram connection failed or timed out") from None
    if not result.get("ok"):
        description = str(result.get("description", "unknown Telegram API error"))[:160]
        raise RuntimeError(f"Telegram rejected the message: {description}")

def main() -> int:
    send_message("✅ اتصال ربات آربیتراژ والکس و نوبیتکس برقرار شد.\nحالت فعلی: فقط پایش و شبیه‌سازی؛ معامله واقعی غیرفعال است.")
    print("Telegram test message sent successfully.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
