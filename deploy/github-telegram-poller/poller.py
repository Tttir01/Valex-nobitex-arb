import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

TG = "https://api.telegram.org"
GH = "https://api.github.com"
TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
OWNER_ID = os.getenv("TELEGRAM_OWNER_USER_ID", "")
GH_TOKEN = os.environ["GITHUB_TOKEN"]
REPO = os.environ["GITHUB_REPOSITORY"]
REF = os.getenv("GITHUB_REF_NAME", "main")
WORKFLOW = "arbitrage-autonomous-agent.yml"
OFFSET_FILE = Path("state/telegram-update-offset.txt")


def api(url, data=None, headers=None, timeout=35):
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, headers=headers or {}, method="GET" if data is None else "POST")
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode())


def tg(method, data):
    result = api(f"{TG}/bot{TOKEN}/{method}", data, {"Content-Type": "application/json"})
    if not result.get("ok"):
        raise RuntimeError(f"Telegram {method} failed")
    return result.get("result")


def send(chat_id, text, menu=True):
    payload = {"chat_id": chat_id, "text": text[:3900], "disable_web_page_preview": True}
    if menu:
        payload["reply_markup"] = {
            "keyboard": [
                [{"text": "📊 وضعیت ربات"}, {"text": "🔄 اسکن فوری"}],
                [{"text": "🧪 اجرای شبیه‌سازی"}, {"text": "📈 وضعیت حالت آزمایشی"}],
                [{"text": "🔒 معامله واقعی (قفل)"}, {"text": "🛑 توقف اسکن"}],
                [{"text": "🔃 منوی اصلی"}],
            ],
            "resize_keyboard": True,
            "one_time_keyboard": False,
            "is_persistent": True,
        }
    tg("sendMessage", payload)


def gh(path, method="GET", payload=None):
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {GH_TOKEN}",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
    }
    body = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(f"{GH}/repos/{REPO}{path}", data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as response:
        raw = response.read()
        return None if not raw else json.loads(raw.decode())


def status(chat_id):
    q = urllib.parse.urlencode({"branch": REF, "per_page": 5})
    data = gh(f"/actions/workflows/{WORKFLOW}/runs?{q}")
    runs = data.get("workflow_runs", [])
    if not runs:
        send(chat_id, "هنوز اجرای ثبت‌شده‌ای برای اسکنر پیدا نشد.")
        return
    labels = {"queued": "در صف", "requested": "درخواست‌شده", "waiting": "در انتظار", "in_progress": "در حال اجرا", "completed": "پایان‌یافته"}
    lines = [f"{i}. {labels.get(r.get('status'), r.get('status'))} — {r.get('conclusion') or 'بدون نتیجه'} | اجرا #{r.get('run_number')}" for i, r in enumerate(runs, 1)]
    send(chat_id, "📊 وضعیت اسکنر\n" + "\n".join(lines) + "\n\n🔒 معامله واقعی غیرفعال است.")


def scan(chat_id):
    gh(f"/actions/workflows/{WORKFLOW}/dispatches", "POST", {"ref": REF})
    send(chat_id, "✅ درخواست اسکن به GitHub Actions ارسال شد.\nحالت فقط‌خواندنی/شبیه‌سازی است؛ سفارش واقعی غیرفعال است.")


def stop(chat_id):
    q = urllib.parse.urlencode({"branch": REF, "per_page": 20})
    data = gh(f"/actions/workflows/{WORKFLOW}/runs?{q}")
    active = [r for r in data.get("workflow_runs", []) if r.get("status") in ("queued", "requested", "waiting", "in_progress")]
    for run in active:
        gh(f"/actions/runs/{run['id']}/cancel", "POST")
    send(chat_id, f"🛑 درخواست توقف برای {len(active)} اجرای اسکن ثبت شد. این کار سفارش صرافی را لغو نمی‌کند.")


def handle(update):
    msg = update.get("message") or {}
    text = (msg.get("text") or "").strip()
    chat = msg.get("chat") or {}
    sender = msg.get("from") or {}
    chat_id = str(chat.get("id", ""))
    user_id = str(sender.get("id", ""))
    if not text or chat.get("type") != "private":
        return
    command = text.split()[0].lower().split("@")[0] if text.startswith("/") else text

    if command == "/myid":
        send(chat_id, f"شناسه گفت‌وگو: {chat_id}\nشناسه حساب تلگرام: {user_id}\nبرای فعال شدن کنترل‌ها، شناسه حساب را در GitHub Secret با نام TELEGRAM_OWNER_USER_ID ذخیره کنید.", False)
        return

    if not CHAT_ID or not OWNER_ID or chat_id != CHAT_ID or user_id != OWNER_ID:
        return

    if command in ("/start", "/menu", "/help", "🔃 منوی اصلی"):
        send(chat_id, "پنل کنترل آربیتراژ والکس و نوبیتکس آماده است. اسکن‌ها فقط‌خواندنی/شبیه‌سازی هستند.")
    elif command in ("/status", "📊 وضعیت ربات"):
        status(chat_id)
    elif command in ("/scan", "🔄 اسکن فوری", "🧪 اجرای شبیه‌سازی"):
        scan(chat_id)
    elif command == "📈 وضعیت حالت آزمایشی":
        send(chat_id, "🧪 حالت شبیه‌سازی اجباری است. ثبت سفارش واقعی غیرفعال است.")
    elif command in ("/stop", "🛑 توقف اسکن"):
        stop(chat_id)
    elif command in ("/live", "🔒 معامله واقعی (قفل)"):
        send(chat_id, "🔒 معامله واقعی در کد پروژه قفل است و از تلگرام قابل فعال‌سازی نیست.")


def main():
    OFFSET_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        offset = int(OFFSET_FILE.read_text().strip() or "0")
    except (FileNotFoundError, ValueError):
        offset = 0
    deadline = time.monotonic() + 225
    while time.monotonic() < deadline:
        updates = tg("getUpdates", {"offset": offset, "timeout": 20, "allowed_updates": ["message"]})
        for update in updates:
            offset = max(offset, int(update["update_id"]) + 1)
            try:
                handle(update)
            except Exception as exc:
                msg = update.get("message") or {}
                if (msg.get("chat") or {}).get("type") == "private":
                    try:
                        send(str(msg["chat"]["id"]), f"خطا در اجرای فرمان: {str(exc)[:250]}")
                    except Exception:
                        pass
        OFFSET_FILE.write_text(str(offset) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
