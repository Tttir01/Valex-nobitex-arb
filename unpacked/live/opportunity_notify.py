"""Telegram scan reports and deduplicated opportunity alerts."""
from __future__ import annotations

import json
import hashlib
import logging
import os
import time
from pathlib import Path
from typing import Iterable

from live.cycle import ArbitrageOpportunity
from live.telegram_notify import send_message
from config import PUBLIC_SCAN_ONLY

log = logging.getLogger("live.telegram_alerts")


def _finite_float(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if __import__("math").isfinite(number) else None


def _state_path() -> Path:
    return Path(os.getenv("TELEGRAM_ALERT_STATE", "data/telegram-alert-history.json"))


def _split_telegram_message(message: str, limit: int = 3800) -> list[str]:
    """Split a report at line boundaries so every diagnostic remains visible."""
    if len(message) <= limit:
        return [message]
    chunks: list[str] = []
    current = ""
    for line in message.splitlines():
        candidate = line if not current else current + chr(10) + line
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        while len(line) > limit:
            chunks.append(line[:limit])
            line = line[limit:]
        current = line
    if current:
        chunks.append(current)
    return chunks


def _load_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise RuntimeError("Telegram alert history has an invalid structure; refusing to send")
        return data
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        # Losing a persisted outbox/cooldown file can silently discard an
        # interrupted multipart report or resend already delivered alerts.
        # Fail closed instead of replacing uncertain state with an empty one.
        raise RuntimeError("Telegram alert history is unreadable; refusing to send") from exc




_OUTBOX_KEY = "__telegram_outbox_v1__"


def _persist_state(path: Path, state: dict) -> None:
    """Atomically persist alert cooldowns and the multipart delivery outbox."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    temporary.replace(path)


def _send_pending_outbox(path: Path, state: dict) -> tuple[bool, bool]:
    """Resume a saved multipart report; confirmed chunks are not resent.

    Delivery is at-least-once across process crashes: a crash after Telegram
    accepts a chunk but before its checkpoint is persisted can still duplicate
    that one chunk. Telegram Bot API has no idempotency key for sendMessage.
    """
    pending = state.get(_OUTBOX_KEY)
    if not isinstance(pending, dict):
        return False, True
    chunks = pending.get("chunks")
    if (not isinstance(chunks, list) or not chunks
            or not all(isinstance(part, str) and part and len(part) <= 3800 for part in chunks)):
        log.error("Telegram outbox chunks are invalid or exceed the 3800-character limit; refusing to discard pending report")
        return True, False
    raw_next_part = pending.get("next_part", 0)
    # JSON checkpoints are written as integers by this module. Do not coerce
    # strings, floats, or booleans: accepting them can hide malformed/corrupt
    # delivery state and advance the outbox from an ambiguous position.
    if type(raw_next_part) is not int:
        log.error("Telegram outbox checkpoint is not an integer; refusing to discard pending report")
        return True, False
    next_part = raw_next_part
    if next_part < 0 or next_part > len(chunks):
        log.error("Telegram outbox checkpoint is out of range; refusing to discard pending report")
        return True, False
    sent_at = pending.get("sent_at")
    alert_keys = pending.get("alert_keys")
    if (isinstance(sent_at, bool) or not isinstance(sent_at, int) or sent_at < 0
            or not isinstance(alert_keys, list)
            or any(not isinstance(key, str) or not key.strip() for key in alert_keys)
            or len(alert_keys) != len(set(alert_keys))):
        log.error("Telegram outbox delivery metadata is invalid; refusing to send or discard pending report")
        return True, False

    try:
        try:
            send_interval = max(1.0, min(10.0, float(os.getenv("TELEGRAM_MULTIPART_INTERVAL_SECONDS", "1.1"))))
        except (TypeError, ValueError, OverflowError):
            send_interval = 1.1
        for index in range(next_part, len(chunks)):
            # Telegram recommends no more than one message per second per chat.
            # Pace only between chunks sent in this process; never delay a resumed
            # first chunk because the previous process may have stopped long ago.
            if index > next_part:
                time.sleep(send_interval)
            send_message(chunks[index])
            pending["next_part"] = index + 1
            _persist_state(path, state)
    except Exception as exc:
        log.warning(
            "Telegram multipart report paused at part %s/%s (report_id=%s): %s; "
            "next scan resumes from this unconfirmed part; duplicate delivery is "
            "possible if Telegram accepted the request before the connection failed",
            pending.get("next_part", next_part), len(chunks),
            pending.get("report_id", "unknown"), str(exc)[:180],
        )
        return True, False

    for key in alert_keys:
        state[key] = sent_at
    del state[_OUTBOX_KEY]
    try:
        _persist_state(path, state)
    except OSError as exc:
        log.warning("Telegram outbox completion could not be persisted: %s", type(exc).__name__)
        return True, False
    return True, True

def notify_opportunities(opportunities: Iterable[ArbitrageOpportunity], usdt_toman_rate: float | None = None, rate_source: str = "نوبیتکس", rejected_diagnostics: Iterable[dict] = (), balance_results: dict[str, tuple[bool, str]] | None = None, paper_results: dict[str, str] | None = None) -> int:
    """Report every qualifying opportunity; cooldown suppresses alerts, not visibility."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        log.warning("Telegram report skipped: credentials are not configured")
        return 0

    path = _state_path()
    try:
        state = _load_state(path)
    except RuntimeError as exc:
        log.error("%s", exc)
        return 0
    had_pending, pending_ok = _send_pending_outbox(path, state)
    if had_pending and not pending_ok:
        # Never overwrite an interrupted report that could not be fully resumed.
        return 0
    if had_pending:
        # The previous multipart report is now fully delivered. Continue and
        # publish this scan too; returning here silently dropped one scan report.
        log.info("Telegram previous multipart report resumed successfully; continuing with current scan")

    items = list(opportunities)
    rejected = list(rejected_diagnostics)
    positive_rejected: list[dict] = []
    below_threshold_near_misses: list[dict] = []
    for row in rejected:
        pct = _finite_float(row.get("estimated_net_pct", 0))
        quote = _finite_float(row.get("estimated_net_quote", 0))
        required = _finite_float(row.get("required_net_pct", 0))
        if pct is None or quote is None:
            continue
        is_near_miss = required is not None and required > 0 and 0 < pct < required
        if is_near_miss:
            below_threshold_near_misses.append(row)
        elif pct > 0 and quote > 0:
            positive_rejected.append(row)
    now = int(time.time())
    cooldown = max(60, int(os.getenv("TELEGRAM_ALERT_COOLDOWN_SECONDS", "3600")))
    fresh: list[ArbitrageOpportunity] = []
    keys: list[str] = []
    freshness: dict[int, bool] = {}

    for opp in items:
        key = "|".join((opp.symbol.upper(), opp.buy_exchange.lower(), opp.sell_exchange.lower()))
        try:
            last_sent = int(state.get(key, 0))
        except (TypeError, ValueError):
            last_sent = 0
        is_fresh = now - last_sent >= cooldown
        freshness[id(opp)] = is_fresh
        if is_fresh:
            fresh.append(opp)
            keys.append(key)

    execution_mode = (
        "حالت اجرا: PUBLIC SCAN ONLY؛ موجودی حساب‌ها بررسی نشده؛ بدون شبیه‌سازی سفارش و بدون معامله واقعی."
        if PUBLIC_SCAN_ONLY else
        "حالت اجرا: PAPER ONLY؛ این گزارش به‌تنهایی تأیید موجودی یا مجوز معامله واقعی نیست."
    )
    balance_results = balance_results or {}
    paper_results = paper_results or {}

    def _balance_key(opp: ArbitrageOpportunity) -> str:
        return "|".join((opp.symbol.upper(), opp.buy_exchange.lower(), opp.sell_exchange.lower()))

    def _balance_status(opp: ArbitrageOpportunity) -> str:
        if PUBLIC_SCAN_ONLY:
            return "PUBLIC_THEORETICAL — موجودی بررسی نشده"
        result = balance_results.get(_balance_key(opp))
        if result is None:
            return "BALANCE_STATUS_UNKNOWN — نتیجه کنترل موجودی ثبت نشده"
        eligible, reason = result
        if eligible:
            return "BALANCE_READY_PAPER_ONLY — موجودی آزاد و کنترل سفارش باز تأیید شد"
        safe_reason = str(reason or "کنترل موجودی ناموفق")[:150]
        return f"THEORETICAL_ONLY — {safe_reason}"

    def _paper_status(opp: ArbitrageOpportunity) -> str:
        status = paper_results.get(_balance_key(opp))
        if status is None:
            return "NOT_REPORTED — وضعیت اجرای Paper ثبت نشده"
        if status == "PAPER_RECORDED":
            return "PAPER_RECORDED — در دفتر شبیه‌سازی ثبت شد؛ سفارش واقعی ارسال نشد"
        return f"PAPER_NOT_RECORDED — {str(status)[:200]}"

    balance_ready_count = sum(
        1 for opp in items
        if not PUBLIC_SCAN_ONLY
        and (balance_results.get(_balance_key(opp)) is not None)
        and bool(balance_results[_balance_key(opp)][0])
    )
    balance_blocked_count = sum(
        1 for opp in items
        if not PUBLIC_SCAN_ONLY
        and (balance_results.get(_balance_key(opp)) is not None)
        and not bool(balance_results[_balance_key(opp)][0])
    )
    balance_unknown_count = 0 if PUBLIC_SCAN_ONLY else len(items) - balance_ready_count - balance_blocked_count
    lines = [
        "📊 گزارش خودکار اسکن آربیتراژ والکس و نوبیتکس",
        "وضعیت: اسکن بازار با موفقیت انجام شد.",
        f"فرصت‌های واجد شرایط: {len(items)}",
        execution_mode,
        (
            "کنترل موجودی: فقط داده عمومی؛ هیچ موجودی‌ای تأیید نشده."
            if PUBLIC_SCAN_ONLY else
            f"کنترل موجودی آزاد: تأییدشده برای PAPER={balance_ready_count} | رد/مسدود={balance_blocked_count} | نامشخص={balance_unknown_count}"
        ),
        "⚠️ این کنترل فقط موجودی آزاد و وضعیت سفارش باز را می‌سنجد؛ سود و امکان اجرای واقعی را تضمین نمی‌کند.",
        "⚠️ هزینه انتقال اولیه/Seed در سودها لحاظ نشده؛ شبکه و کارمزد برداشت باید جداگانه تطبیق داده شود.",
        "",
    ]
    if positive_rejected:
        positive_usdt = sum(
            float(row["estimated_net_quote"]) for row in positive_rejected
            if str(row.get("quote_currency", "")).upper() == "USDT"
        )
        positive_toman = sum(
            float(row["estimated_net_quote"]) for row in positive_rejected
            if str(row.get("quote_currency", "")).upper() == "TOMAN"
        )
        lines.extend([
            f"🟠 سناریوهای دارای سود مثبت اما ردشده در کنترل ایمنی: {len(positive_rejected)}",
            f"💵 جمع برآورد سناریوهای USDT ردشده: {positive_usdt:.6f} USDT"
            + (f" ≈ {positive_usdt * usdt_toman_rate:,.0f} تومان" if usdt_toman_rate and usdt_toman_rate > 0 else ""),
            f"💴 جمع برآورد سناریوهای تومانی ردشده: {positive_toman:,.0f} تومان",
            "⚠️ این جمع، سود قابل تحقق یا قابل جمع‌کردن قطعی نیست؛ سناریوها ممکن است هم‌پوشان باشند و تا رفع علت رد، قابل اجرا نیستند.",
            "",
        ])

    if below_threshold_near_misses:
        ranked_near_misses = sorted(
            below_threshold_near_misses,
            key=lambda row: _finite_float(row.get("estimated_net_pct")) or 0.0,
            reverse=True,
        )
        lines.extend([
            f"🟡 بهترین مسیرهای نزدیک به حداقل سود ({len(below_threshold_near_misses)} مورد؛ تأییدنشده):",
            "این مسیرها سود مثبت دارند اما به آستانه لازم نرسیده‌اند؛ وارد صف اجرا نمی‌شوند.",
        ])
        for index, row in enumerate(ranked_near_misses[:5], 1):
            pct = _finite_float(row.get("estimated_net_pct"))
            required = _finite_float(row.get("required_net_pct"))
            quote = _finite_float(row.get("estimated_net_quote"))
            if pct is None or required is None or quote is None:
                continue
            gap = required - pct
            currency = str(row.get("quote_currency", ""))
            symbol = str(row.get("symbol", "نامشخص"))
            route = ""
            if row.get("buy_exchange") and row.get("sell_exchange"):
                route = f" | {row['buy_exchange']} → {row['sell_exchange']}"
            amount = f"{quote:,.0f} تومان" if currency.upper() == "TOMAN" else f"{quote:.6f} {currency or 'واحد'}"
            lines.append(
                f"{index}) {symbol}{route} | سود خالص: {pct:.3f}٪ | حد لازم: {required:.3f}٪ "
                f"| فاصله تا حد: {gap:.3f} واحد درصد | برآورد: {amount}"
            )
        if len(ranked_near_misses) > 5:
            lines.append(f"… {len(ranked_near_misses) - 5} مسیر نزدیک دیگر ثبت شد.")
        lines.append("⚠️ این‌ها صرفاً تشخیصی‌اند؛ سودشان تضمین‌شده نیست و معامله‌ای برایشان انجام نشده.")
        lines.append("")

    if not items:
        lines.append("ℹ️ در این نوبت هیچ فرصت آربیتراژی با حداقل سود خالصِ تأییدشده پیدا نشد.")
    else:
        usdt_items = [x for x in items if getattr(x, "quote_currency", "USDT") == "USDT"]
        toman_items = [x for x in items if getattr(x, "quote_currency", "USDT") == "TOMAN"]
        usdt_profit = sum(max(0.0, x.estimated_net_profit_quote) for x in usdt_items)
        toman_profit = sum(max(0.0, x.estimated_net_profit_quote) for x in toman_items)
        lines.extend([
            f"🔔 هشدارهای تازه: {len(fresh)} | فرصت‌های داخل بازه تکرار: {len(items) - len(fresh)}",
            f"💰 مجموع سود خالص تخمینی: {usdt_profit:.6f} USDT",
            (f"💱 نرخ تبدیل زنده: هر تتر ≈ {usdt_toman_rate:,.0f} تومان (منبع: {rate_source})" if usdt_toman_rate and usdt_toman_rate > 0 else "⚠️ نرخ زنده USDT/IRT در دسترس نیست؛ مبلغ تومانی سود تتری محاسبه نشد."),
            (f"💵 مجموع سود تخمینی به تومان: {usdt_profit * usdt_toman_rate:,.0f} تومان" if usdt_toman_rate and usdt_toman_rate > 0 else ""),
            f"💴 مجموع سود فرصت‌های بازار ریالی: {toman_profit:,.0f} تومان",
            "ℹ️ این سود تحقق‌یافته نیست؛ مجموع‌ها تخمینی‌اند و فرصت‌ها ممکن است هم‌پوشان باشند.",
            "📋 فهرست فرصت‌ها (بر اساس سود خالص تخمینی):",
            "⚠️ ارقام تخمینی‌اند؛ عمق بازار، کارمزد و لغزش قیمت می‌توانند نتیجه واقعی را تغییر دهند.",
            "",
        ])
        # Include every qualifying opportunity; the multipart sender below
        # splits long reports without dropping candidates.
        for index, opp in enumerate(items, 1):
            status = "🆕 هشدار تازه" if freshness[id(opp)] else "🔁 در بازه جلوگیری از تکرار"
            lines.append(
                f"{index}) {opp.symbol} | خرید {opp.buy_exchange} → فروش {opp.sell_exchange}\n"
                f"   خرید میانگین: {opp.buy_price:.10g} | فروش میانگین: {opp.sell_price:.10g}\n"
                f"   وضعیت: {_balance_status(opp)}\n"
                f"   سود خالص تخمینی: {opp.estimated_net_profit_pct:.3f}٪ | "
                + (f"{opp.estimated_net_profit_quote:.6f} USDT"
                   + (f" ≈ {opp.estimated_net_profit_quote * usdt_toman_rate:,.0f} تومان" if usdt_toman_rate and usdt_toman_rate > 0 else "")
                   if getattr(opp, "quote_currency", "USDT") == "USDT"
                   else f"{opp.estimated_net_profit_quote:,.0f} تومان")
                + f" | {status}\n"
                + f"   وضعیت شبیه‌سازی: {_paper_status(opp)}"
            )

    near_miss_ids = {id(row) for row in below_threshold_near_misses}
    safety_rejected = [row for row in rejected if id(row) not in near_miss_ids]
    if safety_rejected:
        lines.extend(["", "🧪 موارد ردشده در کنترل ایمنی (این‌ها فرصت تأییدشده نیستند):"])
        ranked = sorted(
            safety_rejected,
            key=lambda row: _finite_float(row.get("estimated_net_pct")) if _finite_float(row.get("estimated_net_pct")) is not None else float("-inf"),
            reverse=True,
        )
        # Keep Telegram delivery bounded: report every qualified opportunity above,
        # but cap verbose rejected-market diagnostics and summarize the remainder.
        # Rejected diagnostics are not executable opportunities; full counts remain
        # available in the scan logs/artifact.
        rejected_report_limit = max(1, min(50, int(os.getenv("TELEGRAM_REJECTED_DIAGNOSTIC_LIMIT", "30"))))
        for index, row in enumerate(ranked[:rejected_report_limit], 1):
            symbol = str(row.get("symbol", "نامشخص"))
            reason = str(row.get("reason", "علت نامشخص"))[:300]
            pct = row.get("estimated_net_pct")
            quote = row.get("estimated_net_quote")
            currency = str(row.get("quote_currency", ""))
            detail = ""
            safe_pct = _finite_float(pct)
            safe_quote = _finite_float(quote)
            if safe_pct is not None and safe_quote is not None:
                detail = f" | برآورد قبل از رد: {safe_pct:.3f}٪، {safe_quote:,.0f} " + ("تومان" if currency == "TOMAN" else currency)
                if currency == "USDT" and usdt_toman_rate and usdt_toman_rate > 0:
                    detail += f" ≈ {safe_quote * usdt_toman_rate:,.0f} تومان"
            age = _finite_float(row.get("age_seconds"))
            if age is not None:
                detail += f" | عمر آخرین معامله: {age:.0f} ثانیه"
            elif str(row.get("freshness_status", "")).lower() == "unavailable":
                detail += " | عمر آخرین معامله: نامشخص (timestamp دریافت نشد)"
            route = ""
            if row.get("buy_exchange") and row.get("sell_exchange"):
                route = f" | خرید {row['buy_exchange']} → فروش {row['sell_exchange']}"
            prices = ""
            buy_price = _finite_float(row.get("buy_price"))
            sell_price = _finite_float(row.get("sell_price"))
            if buy_price is not None and sell_price is not None:
                prices = f" | VWAP خرید {buy_price:.10g} / فروش {sell_price:.10g}"
            lines.append(f"{index}) {symbol}{route} — رد شد: {reason}{detail}{prices}")
        omitted_rejections = len(ranked) - min(len(ranked), rejected_report_limit)
        if omitted_rejections:
            lines.append(
                f"… جزئیات {omitted_rejections} مورد ردشده دیگر برای کوتاه‌ماندن پیام تلگرام در فایل گزارش اجرا نگهداری شد."
            )
        lines.append("⚠️ سودهای این بخش صرفاً محاسبه اولیه‌اند و به‌دلیل رد کنترل ایمنی، قابل معامله یا سود قطعی محسوب نمی‌شوند.")

    message = "\n".join(lines)
    report_id = hashlib.sha256(message.encode("utf-8")).hexdigest()[:10]
    parts = _split_telegram_message(message, limit=3650)
    if len(parts) > 1:
        parts = [
            f"📄 گزارش {report_id} | بخش {index} از {len(parts)}\n" + part
            for index, part in enumerate(parts, 1)
        ]
    state[_OUTBOX_KEY] = {
        "report_id": report_id,
        "chunks": parts,
        "next_part": 0,
        "sent_at": now,
        "alert_keys": keys,
    }
    try:
        _persist_state(path, state)
    except OSError as exc:
        log.warning("Telegram outbox could not be saved; report was not sent: %s", type(exc).__name__)
        return 0

    had_outbox, delivered = _send_pending_outbox(path, state)
    if not had_outbox or not delivered:
        return 0

    log.info(
        "Telegram scan report sent successfully (qualifying=%d, fresh_alerts=%d)",
        len(items), len(fresh),
    )
    return len(fresh)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    notify_opportunities([])
