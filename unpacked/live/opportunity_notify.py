"""Telegram scan reports and deduplicated opportunity alerts."""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Iterable

from live.cycle import ArbitrageOpportunity
from live.telegram_notify import send_message

log = logging.getLogger("live.telegram_alerts")


def _state_path() -> Path:
    return Path(os.getenv("TELEGRAM_ALERT_STATE", "data/telegram-alert-history.json"))


def _load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        log.warning("Telegram alert history unavailable; starting with empty history")
        return {}


def notify_opportunities(opportunities: Iterable[ArbitrageOpportunity]) -> int:
    """Send a status report on every scan; include fresh opportunities when present."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        log.warning("Telegram report skipped: credentials are not configured")
        return 0

    items = list(opportunities)
    now = int(time.time())
    cooldown = max(60, int(os.getenv("TELEGRAM_ALERT_COOLDOWN_SECONDS", "3600")))
    path = _state_path()
    state = _load_state(path)
    fresh: list[ArbitrageOpportunity] = []
    keys: list[str] = []

    for opp in items:
        key = "|".join((opp.symbol.upper(), opp.buy_exchange.lower(), opp.sell_exchange.lower()))
        try:
            last_sent = int(state.get(key, 0))
        except (TypeError, ValueError):
            last_sent = 0
        if now - last_sent >= cooldown:
            fresh.append(opp)
            keys.append(key)

    lines = [
        "📊 گزارش خودکار اسکن آربیتراژ والکس و نوبیتکس",
        "وضعیت: اسکن بازار با موفقیت انجام شد.",
        f"فرصت‌های واجد شرایط: {len(items)}",
        "حالت اجرا: فقط پایش و شبیه‌سازی؛ معامله واقعی غیرفعال است.",
        "",
    ]
    if not items:
        lines.append("ℹ️ در این نوبت هیچ فرصت آربیتراژ با حداقل سود خالص تعیین‌شده پیدا نشد.")
    elif not fresh:
        lines.append("ℹ️ فرصت واجد شرایط جدیدی برای هشدار نیست؛ هشدارهای قبلی هنوز در بازه جلوگیری از تکرار هستند.")
    else:
        lines.extend([
            f"🔔 فرصت‌های تازه برای اطلاع‌رسانی: {len(fresh)}",
            "⚠️ سودها تخمینی‌اند و تضمین اجرا یا سود نیستند.",
            "",
        ])
        for opp in fresh[:8]:
            lines.extend([
                f"نماد: {opp.symbol}",
                f"خرید: {opp.buy_exchange} | میانگین: {opp.buy_price:.10g}",
                f"فروش: {opp.sell_exchange} | میانگین: {opp.sell_price:.10g}",
                f"سود خالص تخمینی: {opp.estimated_net_profit_pct:.3f}٪",
                "—",
            ])
        if len(fresh) > 8:
            lines.append(f"و {len(fresh) - 8} فرصت دیگر.")

    try:
        send_message("\n".join(lines))
    except Exception as exc:
        log.warning("Telegram scan report failed: %s", str(exc)[:180])
        return 0

    for key in keys:
        state[key] = now
    if keys:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(state, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        except OSError as exc:
            log.warning("Telegram alert history could not be saved: %s", type(exc).__name__)

    log.info("Telegram scan report sent successfully (qualifying=%d, fresh_alerts=%d)", len(items), min(len(fresh), 8))
    return min(len(fresh), 8)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    notify_opportunities([])
