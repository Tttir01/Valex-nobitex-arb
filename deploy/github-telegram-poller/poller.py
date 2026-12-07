import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TG = "https://api.telegram.org"
GH = "https://api.github.com"
BOT = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT = os.getenv("TELEGRAM_CHAT_ID", "")
OWNER = os.getenv("TELEGRAM_OWNER_USER_ID", "")
GHT = os.environ["GITHUB_TOKEN"]
REPO = os.environ["GITHUB_REPOSITORY"]
REF = os.getenv("GITHUB_REF_NAME", "main")
WF = "arbitrage-autonomous-agent.yml"
OFFSET = Path("state/telegram-update-offset.txt")


def request(url, payload=None, headers=None, timeout=35, attempts=4):
    body = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        url, data=body, headers=headers or {},
        method="GET" if payload is None else "POST",
    )
    last_error = None
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                raw = response.read()
                return None if not raw else json.loads(raw.decode())
        except urllib.error.HTTPError as exc:
            # Retry only transient server/rate-limit responses.
            if exc.code not in (408, 425, 429, 500, 502, 503, 504):
                raise
            last_error = exc
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last_error = exc
        if attempt + 1 < attempts:
            time.sleep(min(2 ** attempt, 8))
    raise RuntimeError(
        f"Network request failed after {attempts} attempts: {type(last_error).__name__}"
    ) from last_error


def telegram(method, payload):
    result = request(
        f"{TG}/bot{BOT}/{method}", payload,
        {"Content-Type": "application/json"},
    )
    if not result or not result.get("ok"):
        raise RuntimeError(f"Telegram {method} failed")
    return result.get("result")


def send(chat_id, message, menu=True):
    payload = {"chat_id": chat_id, "text": message[:3900]}
    if menu:
        payload["reply_markup"] = {
            "keyboard": [
                [{"text": "📊 وضعیت ربات"}, {"text": "🔄 اسکن فوری"}],
                [{"text": "🧪 اجرای شبیه‌سازی"}, {"text": "📈 وضعیت حالت آزمایشی"}],
                [{"text": "🔒 معامله واقعی (قفل)"}, {"text": "🛑 توقف اسکن"}],
                [{"text": "🔃 منوی اصلی"}],
            ],
            "resize_keyboard": True, "one_time_keyboard": False, "is_persistent": True,
        }
    telegram("sendMessage", payload)


def github(path, method="GET", payload=None):
    headers = {
        "Accept": "application/vnd.github+json", "Authorization": f"Bearer {GHT}",
        "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json",
    }
    body = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        f"{GH}/repos/{REPO}{path}", data=body, headers=headers, method=method,
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        raw = response.read()
        return None if not raw else json.loads(raw.decode())


def status(chat_id):
    query = urllib.parse.urlencode({"branch": REF, "per_page": 5})
    runs = github(f"/actions/workflows/{WF}/runs?{query}").get("workflow_runs", [])
    if not runs:
        send(chat_id, "هنوز اجرای ثبت‌شده‌ای برای اسکنر پیدا نشد.")
        return
    labels = {
        "queued": "در صف", "requested": "درخواست‌شده", "waiting": "در انتظار",
        "in_progress": "در حال اجرا", "completed": "پایان‌یافته",
    }
    lines = [
        f"{i}. {labels.get(r['status'], r['status'])} — "
        f"{r.get('conclusion') or 'بدون نتیجه'} | اجرا #{r['run_number']}"
        for i, r in enumerate(runs, 1)
    ]
    send(
        chat_id,
        "📊 وضعیت اسکنر GitHub Actions\n" + "\n".join(lines)
        + "\n\n🔒 معامله واقعی غیرفعال است.",
    )


def handle(update):
    msg = update.get("message") or {}
    text = (msg.get("text") or "").strip()
    chat = msg.get("chat") or {}
    sender = msg.get("from") or {}
    chat_id, user_id = str(chat.get("id", "")), str(sender.get("id", ""))
    if not text or chat.get("type") != "private":
        return
    cmd = text.split()[0].lower().split("@")[0] if text.startswith("/") else text
    if cmd == "/myid":
        send(
            chat_id,
            f"شناسه گفت‌وگو: {chat_id}\nشناسه حساب تلگرام: {user_id}\n"
            "برای فعال‌سازی کنترل‌ها، شناسه حساب را با نام "
            "TELEGRAM_OWNER_USER_ID در GitHub Actions Secrets ذخیره کنید.",
            False,
        )
        return
    if not CHAT or not OWNER or chat_id != CHAT or user_id != OWNER:
        return
    if cmd in ("/start", "/menu", "/help", "🔃 منوی اصلی"):
        send(chat_id, "پنل کنترل والکس و نوبیتکس آماده است. اسکن‌ها فقط‌خواندنی و شبیه‌سازی هستند.")
    elif cmd in ("/status", "📊 وضعیت ربات"):
        status(chat_id)
    elif cmd in ("/scan", "🔄 اسکن فوری", "🧪 اجرای شبیه‌سازی"):
        github(f"/actions/workflows/{WF}/dispatches", "POST", {"ref": REF})
        send(chat_id, "✅ درخواست اسکن ارسال شد. حالت فقط‌خواندنی/شبیه‌سازی است؛ سفارش واقعی غیرفعال است.")
    elif cmd == "📈 وضعیت حالت آزمایشی":
        send(chat_id, "🧪 شبیه‌سازی اجباری است. هیچ سفارش واقعی ثبت نمی‌شود.")
    elif cmd in ("/stop", "🛑 توقف اسکن"):
        query = urllib.parse.urlencode({"branch": REF, "per_page": 20})
        runs = github(f"/actions/workflows/{WF}/runs?{query}").get("workflow_runs", [])
        active = [
            r for r in runs
            if r.get("status") in ("queued", "requested", "waiting", "in_progress")
        ]
        for run in active:
            github(f"/actions/runs/{run['id']}/cancel", "POST")
        send(
            chat_id,
            f"🛑 درخواست توقف {len(active)} اجرای اسکن ثبت شد. سفارش صرافی لغو نمی‌شود.",
        )
    elif cmd in ("/live", "🔒 معامله واقعی (قفل)"):
        send(chat_id, "🔒 معامله واقعی در کد پروژه قفل است و از تلگرام فعال نمی‌شود.")


def main():
    OFFSET.parent.mkdir(parents=True, exist_ok=True)
    try:
        offset = int(OFFSET.read_text().strip() or "0")
    except (FileNotFoundError, ValueError):
        offset = 0
    deadline = time.monotonic() + 225
    while time.monotonic() < deadline:
        try:
            updates = telegram(
                "getUpdates",
                {"offset": offset, "timeout": 20, "allowed_updates": ["message"]},
            ) or []
        except (RuntimeError, urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            # Keep the scheduled poller green during transient Telegram network failures.
            print(f"Telegram polling temporarily unavailable: {type(exc).__name__}")
            time.sleep(8)
            continue
        for update in updates:
            offset = max(offset, int(update["update_id"]) + 1)
            try:
                handle(update)
            except Exception as exc:
                msg = update.get("message") or {}
                if (msg.get("chat") or {}).get("type") == "private":
                    try:
                        send(
                            str(msg["chat"]["id"]),
                            f"خطا در اجرای فرمان: {str(exc)[:240]}",
                        )
                    except Exception:
                        pass
        OFFSET.write_text(str(offset) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
