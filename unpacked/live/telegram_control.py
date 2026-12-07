"""Telegram inline control panel for the Wallex/Nobitex scanner.

This process is intended to run continuously as a dedicated worker. It never
places, cancels, transfers, or withdraws exchange orders. Real trading remains
hard-disabled in config.py; the real-mode button is informational only.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

log = logging.getLogger("live.telegram_control")
ROOT = Path(__file__).resolve().parents[1]
# Load local unpacked/.env before reading Telegram token and owner allowlist.
# This keeps Termux setup simple while secrets remain outside Git.
from config import _load_env_file
_load_env_file()
OFFSET_PATH = Path(os.getenv("TELEGRAM_CONTROL_OFFSET_PATH", "data/telegram-control-offset.txt"))
_scan_process: subprocess.Popen | None = None


def control_keyboard() -> dict[str, Any]:
    """Return a persistent Telegram reply keyboard shown at the bottom of the chat."""
    return {
        "keyboard": [
            [
                {"text": "📊 وضعیت ربات"},
                {"text": "🔄 اسکن فوری"},
            ],
            [
                {"text": "🧪 اجرای شبیه‌سازی"},
                {"text": "📈 وضعیت حالت آزمایشی"},
            ],
            [
                {"text": "🔒 معامله واقعی (قفل)"},
                {"text": "🛑 توقف اسکن"},
            ],
            [{"text": "🔃 منوی اصلی"}],
        ],
        "resize_keyboard": True,
        "one_time_keyboard": False,
        "is_persistent": True,
        "input_field_placeholder": "یک فرمان از دکمه‌های پایین انتخاب کنید",
    }


def _api(method: str, payload: dict[str, Any], timeout: int = 40) -> dict[str, Any]:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
    url = f"https://api.telegram.org/bot{token}/{method}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(f"Telegram {method} failed: {str(result.get('description', 'unknown'))[:160]}")
    return result


def _send(chat_id: str | int, text: str, with_menu: bool = True) -> None:
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text[:3900],
        "disable_web_page_preview": True,
    }
    if with_menu:
        payload["reply_markup"] = control_keyboard()
    _api("sendMessage", payload, timeout=20)


def _authorized(chat_id: Any, user_id: Any, chat_type: Any) -> bool:
    """Allow exactly one Telegram account in its private chat; groups are denied."""
    allowed_chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    owner_user = os.getenv("TELEGRAM_OWNER_USER_ID", "").strip()
    return (
        bool(allowed_chat and owner_user)
        and str(chat_id) == allowed_chat
        and str(user_id) == owner_user
        and str(chat_type).lower() == "private"
    )


def _scan_running() -> bool:
    return _scan_process is not None and _scan_process.poll() is None


def _start_scan() -> str:
    global _scan_process
    if _scan_running():
        return "⏳ اسکن دیگری در حال اجراست؛ از اجرای تکراری جلوگیری شد."
    env = os.environ.copy()
    env["PAPER_MODE"] = "true"
    env["ENABLE_LIVE_TRADING"] = "false"
    env["PUBLIC_SCAN_ONLY"] = "false"
    command = [
        sys.executable, "-m", "live.run_live", "--once",
        "--all-common-markets", "--amount", env.get("TRADE_AMOUNT_USDT", "12"),
    ]
    _scan_process = subprocess.Popen(
        command, cwd=str(ROOT), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return f"🔄 اسکن فقط‌خواندنی/شبیه‌سازی آغاز شد. شناسه فرایند: {_scan_process.pid}\nهیچ سفارش واقعی ارسال نمی‌شود."


def _stop_scan() -> str:
    global _scan_process
    if not _scan_running():
        _scan_process = None
        return "ℹ️ اسکن فعالی برای توقف وجود ندارد. معامله واقعی نیز در این نسخه قفل است."
    assert _scan_process is not None
    pid = _scan_process.pid
    _scan_process.terminate()
    try:
        _scan_process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        _scan_process.kill()
        _scan_process.wait(timeout=3)
    _scan_process = None
    return f"🛑 فرایند اسکن {pid} متوقف شد. این فرمان سفارش صرافی را لغو نمی‌کند؛ معامله واقعی در این نسخه غیرفعال است."


def _status_text() -> str:
    paper = os.getenv("PAPER_MODE", "true").strip().lower() in ("1", "true", "yes", "on")
    wallex = bool(os.getenv("WALLEX_API_KEY", "").strip())
    nobitex = bool(os.getenv("NOBITEX_API_KEY", "").strip())
    return "\n".join([
        "📊 وضعیت کنترل ربات آربیتراژ",
        f"والکس: {'کلید تنظیم شده' if wallex else 'کلید تنظیم نشده'}",
        f"نوبیتکس: {'کلید تنظیم شده' if nobitex else 'کلید تنظیم نشده'}",
        f"حالت شبیه‌سازی: {'فعال' if paper else 'در محیط فعلی تنظیم نشده'}",
        f"اسکن در حال اجرا: {'بله' if _scan_running() else 'خیر'}",
        "معامله واقعی: 🔒 قفل سخت‌افزاری/کدی؛ فعال‌سازی از تلگرام ممکن نیست.",
        "دسترسی پنل: فقط حساب مالک در گفت‌وگوی خصوصی.",
        "این وضعیت، اعتبارسنجی زنده API یا تضمین موجودی نیست.",
    ])


def _handle_callback(callback: dict[str, Any], chat_id: Any) -> None:
    callback_id = callback.get("id")
    data = str(callback.get("data", ""))
    if callback_id:
        try:
            _api("answerCallbackQuery", {"callback_query_id": callback_id}, timeout=10)
        except Exception as exc:
            log.warning("Telegram callback acknowledgement failed: %s", type(exc).__name__)

    if data == "status":
        message = _status_text()
    elif data in ("scan", "paper_scan"):
        message = _start_scan()
    elif data == "paper_status":
        message = "🧪 حالت شبیه‌سازی فعال است. این دکمه تنظیمات محیط را تغییر نمی‌دهد؛ اسکن شبیه‌سازی از دکمه «اجرای شبیه‌سازی» آغاز می‌شود."
    elif data == "live_request":
        message = (
            "🔒 معامله واقعی فعلاً قابل فعال‌سازی نیست. کنترل دکمه‌ای مجوز ارسال سفارش ایجاد نمی‌کند. "
            "ابتدا باید قرارداد ثبت سفارش، حداقل حجم، وضعیت سفارش، تطبیق سفارش و بازیابی خطاهای هر دو صرافی "
            "به‌طور مستقل اعتبارسنجی شوند."
        )
    elif data == "stop":
        message = _stop_scan()
    elif data == "menu":
        message = "پنل کنترل آربیتراژ والکس و نوبیتکس"
    else:
        message = "فرمان ناشناخته است."
    _send(chat_id, message)


def _handle_update(update: dict[str, Any]) -> None:
    message = update.get("message") or update.get("edited_message")
    if message:
        chat = message.get("chat", {})
        chat_id = chat.get("id")
        sender_id = message.get("from", {}).get("id")
        # /myid reveals only the caller's own Telegram identifiers and grants no access.
        raw_text = str(message.get("text", "")).strip()
        # Slash commands may include bot suffixes/arguments; reply-keyboard
        # labels are multi-word Persian strings and must remain intact.
        command = raw_text.split(maxsplit=1)[0].lower() if raw_text.startswith("/") else raw_text
        if command == "/myid":
            if chat.get("type") == "private":
                _send(chat_id, f"شناسه گفت‌وگو: {chat_id}\nشناسه حساب تلگرام: {sender_id}", with_menu=False)
            return
        if not _authorized(chat_id, sender_id, chat.get("type")):
            log.warning("Ignored Telegram command from a non-owner or non-private chat")
            return
        # Reply-keyboard buttons arrive as ordinary text messages. Keep slash
        # commands and bottom buttons mapped to the same action handlers.
        button_actions = {
            "📊 وضعیت ربات": "status",
            "🔄 اسکن فوری": "scan",
            "🧪 اجرای شبیه‌سازی": "paper_scan",
            "📈 وضعیت حالت آزمایشی": "paper_status",
            "🔒 معامله واقعی (قفل)": "live_request",
            "🛑 توقف اسکن": "stop",
            "🔃 منوی اصلی": "menu",
        }
        action = button_actions.get(command)
        if command in ("/start", "/menu", "/help") or action == "menu":
            _send(chat_id, "پنل کنترل آربیتراژ والکس و نوبیتکس؛ دکمه‌های دائمی پایین صفحه آماده‌اند.")
        elif command == "/status" or action == "status":
            _send(chat_id, _status_text())
        elif command == "/scan" or action in ("scan", "paper_scan"):
            _send(chat_id, _start_scan())
        elif action == "paper_status":
            _send(chat_id, "🧪 حالت شبیه‌سازی فعال است. با دکمه «اجرای شبیه‌سازی» اسکن کاغذی اجرا می‌شود؛ هیچ سفارش واقعی ارسال نمی‌شود.")
        elif action == "live_request":
            _send(chat_id, "🔒 معامله واقعی در این نسخه غیرفعال است و از طریق تلگرام فعال نمی‌شود.")
        elif command == "/stop" or action == "stop":
            _send(chat_id, _stop_scan())
        return

    callback = update.get("callback_query")
    if callback:
        message = callback.get("message", {})
        chat = message.get("chat", {})
        chat_id = chat.get("id")
        sender_id = callback.get("from", {}).get("id")
        if not _authorized(chat_id, sender_id, chat.get("type")):
            log.warning("Ignored Telegram callback from a non-owner or non-private chat")
            if callback.get("id"):
                try:
                    _api("answerCallbackQuery", {
                        "callback_query_id": callback["id"],
                        "text": "دسترسی مجاز نیست.",
                        "show_alert": True,
                    }, timeout=10)
                except Exception:
                    pass
            return
        _handle_callback(callback, chat_id)


def _load_offset() -> int:
    try:
        return max(0, int(OFFSET_PATH.read_text(encoding="utf-8").strip()))
    except (OSError, ValueError):
        return 0


def _save_offset(offset: int) -> None:
    OFFSET_PATH.parent.mkdir(parents=True, exist_ok=True)
    OFFSET_PATH.write_text(str(offset), encoding="utf-8")


def main() -> int:
    if not os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
        raise RuntimeError("TELEGRAM_BOT_TOKEN is required")
    # Allow an onboarding-only poller before owner IDs are known. In this mode
    # _authorized() denies every control action; only private /myid is answered.
    owner_configured = bool(
        os.getenv("TELEGRAM_CHAT_ID", "").strip()
        and os.getenv("TELEGRAM_OWNER_USER_ID", "").strip()
    )
    offset = _load_offset()
    if owner_configured:
        log.info("Telegram control worker started; owner-only private-chat access enabled; exchange trading remains disabled")
    else:
        log.warning("Telegram onboarding-only mode: only private /myid is available until both owner IDs are configured")
    while True:
        try:
            result = _api("getUpdates", {
                "offset": offset,
                "timeout": 30,
                "allowed_updates": ["message", "callback_query"],
            }, timeout=40)
            for update in result.get("result", []):
                offset = max(offset, int(update["update_id"]) + 1)
                try:
                    _handle_update(update)
                except Exception as exc:
                    log.exception("Telegram update handler failed: %s", type(exc).__name__)
                _save_offset(offset)
        except KeyboardInterrupt:
            break
        except Exception as exc:
            log.warning("Telegram polling failed: %s", type(exc).__name__)
            time.sleep(3)
    _stop_scan()
    log.info("Telegram control worker stopped")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    raise SystemExit(main())
