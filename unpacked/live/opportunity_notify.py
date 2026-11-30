"""Telegram alerts for estimated, depth-checked paper arbitrage opportunities."""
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
    """Send one grouped message; deduplicate each symbol/direction for a cooldown."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        log.info("Telegram alert credentials absent; opportunity notifications skipped")
        return 0

    now = int(time.time())
    cooldown = max(60, int(os.getenv("TELEGRAM_ALERT_COOLDOWN_SECONDS", "3600")))
    path = _state_path()
    state = _load_state(path)
    fresh: list[ArbitrageOpportunity] = []
    keys: list[str] = []

    for opp in opportunities:
        key = "|".join((opp.symbol.upper(), opp.buy_exchange.lower(), opp.sell_exchange.lower()))
        try:
            last_sent = int(state.get(key, 0))
        except (TypeError, ValueError):
            last_sent = 0
        if now - last_sent >= cooldown:
            fresh.append(opp)
            keys.append(key)

    if not fresh:
        log.info("No new Telegram alerts (all qualifying opportunities are within cooldown)")
        return 0

    lines = [
        "🔔 فرصت آربیتراژ شناسایی شد (فقط پایش؛ بدون سفارش)",
        "⚠️ سودها تخمینی‌اند و تضمین اجرا یا سود نیستند؛ پیش از معامله عمق و کارمزد نهایی را بررسی کنید.",
        "",
    ]
    for opp in fresh[:8]:
        lines.extend([
            f"نماد: {opp.symbol}",
            f"خرید: {opp.buy_exchange} | میانگین: {opp.buy_price:.10g}",
            f"فروش: {opp.sell_exchange} | میانگین: {opp.sell_price:.10g}",
            f"سود خالص تخمینی: {opp.estimated_net_profit_pct:.3f}٪",
            "—",
        ])
    if len(fresh) > 8:
        lines.append(f"و {len(fresh) - 8} فرصت دیگر در گزارش اسکن ثبت شد.")
    message = "\n".join(lines)
    try:
        send_message(message)
    except Exception as exc:
        # Never let a notification outage interrupt the paper scanner.
        log.warning("Telegram opportunity notification failed: %s", str(exc)[:180])
        return 0

    for key in keys:
        state[key] = now
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    except OSError as exc:
        # Message was sent; failure to persist means a later run may repeat it.
        log.warning("Telegram alert history could not be saved: %s", type(exc).__name__)
    log.info("Telegram opportunity alert sent (%d item(s))", min(len(fresh), 8))
    return min(len(fresh), 8)
