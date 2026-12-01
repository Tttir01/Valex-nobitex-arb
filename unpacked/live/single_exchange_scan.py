"""One-shot, read-only independent triangular scan on Wallex and Nobitex."""
from __future__ import annotations

import argparse
import logging
import time

from config import TRADE_AMOUNT_TOMAN, MIN_PROFIT_PCT
from live.exchanges import WallexClient, NobitexClient
from live.account import WallexAccount, NobitexAccount
from live.balance_gate import free_balance
from live.single_exchange import scan_exchange_triangles
from live.telegram_notify import send_message

log = logging.getLogger("live.single_exchange_scan")


def _fresh_nobitex(book: dict, now: float) -> bool:
    """Accept Nobitex Unix seconds/milliseconds or ISO-8601 timestamps."""
    from datetime import datetime, timezone
    raw = book.get("lastUpdate")
    if raw is None:
        return False
    try:
        stamp = float(raw)
        if stamp > 10_000_000_000:
            stamp /= 1000.0
    except (TypeError, ValueError, OverflowError):
        try:
            value = str(raw).strip().replace("Z", "+00:00")
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            stamp = parsed.timestamp()
        except (TypeError, ValueError, OverflowError):
            return False
    return -30 <= now - stamp <= 180


def run(amount_toman: float) -> list:
    reports = []
    scan_successes = 0
    scan_errors = []
    fresh_counts = {}
    for name, client, account in (
        ("wallex", WallexClient(), WallexAccount()),
        ("nobitex", NobitexClient(), NobitexAccount()),
    ):
        try:
            # A triangular cycle starts with Toman on this same exchange. Never
            # size a signal above the authenticated, currently free Toman balance.
            balances = account.balances()
            available_toman = float(free_balance(name, balances, "TMN"))
            capital_toman = min(float(amount_toman), available_toman)
            if capital_toman <= 0:
                raise RuntimeError("no free Toman balance")
            log.info("TRIANGLE CAPITAL | venue=%s requested=%.0f free=%.0f used=%.0f TOMAN",
                     name, amount_toman, available_toman, capital_toman)
            books = client.get_all_depths()
            scan_successes += 1
            now = time.time()
            if name == "nobitex":
                raw_count = len(books)
                books = {s: b for s, b in books.items() if _fresh_nobitex(b, now)}
                if not books:
                    scan_errors.append(
                        f"nobitex: no fresh order books passed timestamp validation (0/{raw_count})"
                    )
            else:
                # Wallex bulk books lack per-book timestamps. Validate every market
                # against recent public trades; sampling only the first 40 symbols
                # silently excluded most markets from otherwise valid triangles.
                from concurrent.futures import ThreadPoolExecutor, as_completed
                eligible = {}
                symbols = sorted(books)
                freshness_stats = {
                    "checked": 0, "fresh": 0, "stale": 0, "future": 0,
                }
                freshness_errors = {}
                def check_symbol(symbol):
                    try:
                        stamp = float(client.get_latest_trade_timestamp(symbol))
                        age = now - stamp
                        if age < -30:
                            return symbol, "future"
                        if age > 300:
                            return symbol, "stale"
                        return symbol, "fresh"
                    except Exception as exc:
                        # Emit only a fixed, non-sensitive reason code. Never log
                        # request URLs, headers, response bodies, or credentials.
                        reason = type(exc).__name__
                        if isinstance(exc, RuntimeError):
                            detail = str(exc)
                            if "response was not successful" in detail:
                                reason = "response_not_successful"
                            elif "list is empty" in detail:
                                reason = "empty_trade_list"
                            elif "timestamps are invalid" in detail:
                                reason = "invalid_trade_timestamps"
                            else:
                                reason = "runtime_error_other"
                        return symbol, "error:" + reason
                with ThreadPoolExecutor(max_workers=16) as pool:
                    futures = [pool.submit(check_symbol, symbol) for symbol in symbols]
                    for future in as_completed(futures):
                        symbol, status = future.result()
                        freshness_stats["checked"] += 1
                        if status.startswith("error:"):
                            error_type = status.split(":", 1)[1]
                            freshness_errors[error_type] = freshness_errors.get(error_type, 0) + 1
                        else:
                            freshness_stats[status] += 1
                        if status == "fresh":
                            eligible[symbol] = books[symbol]
                log.info(
                    "WALLEX FRESHNESS DIAGNOSTICS | checked=%d fresh=%d stale_over_300s=%d "
                    "future_over_30s=%d",
                    freshness_stats["checked"], freshness_stats["fresh"],
                    freshness_stats["stale"], freshness_stats["future"],
                )
                log.info("WALLEX FRESHNESS ERROR TYPES | %s",
                         ", ".join(f"{kind}={count}" for kind, count in sorted(freshness_errors.items()))
                         or "none")
                books = eligible
            fresh_counts[name] = len(books)
            found = scan_exchange_triangles(name, books, capital_toman, MIN_PROFIT_PCT)
            log.info("SINGLE-EXCHANGE TRIANGLES | venue=%s fresh_books=%d qualified=%d",
                     name, len(books), len(found))
            for item in found[:15]:
                log.info("TRIANGLE | venue=%s path=%s markets=%s start=%.0f final=%.0f net=%.0f TOMAN pct=%.4f",
                         name, " -> ".join(item.path), " / ".join(item.markets),
                         item.start_toman, item.final_toman, item.net_profit_toman,
                         item.net_profit_pct)
            reports.extend(found[:15])
        except Exception as exc:
            scan_errors.append(f"{name}: {type(exc).__name__}")
            log.exception("SINGLE-EXCHANGE SCAN FAILED | venue=%s error=%s", name, type(exc).__name__)

    message = [
        "🔺 گزارش آربیتراژ تک‌صرافی والکس و نوبیتکس",
        f"سرمایه درخواستی: {amount_toman:,.0f} تومان | سرمایه هر صرافی حداکثر به موجودی آزاد تومانی محدود شده است.",
        f"حداقل سود خالص: {MIN_PROFIT_PCT:.3f}٪",
        "حالت: فقط خواندن بازار و محاسبه؛ هیچ سفارشی ثبت نشده است.",
    ]
    for venue in ("wallex", "nobitex"):
        if venue in fresh_counts:
            message.append(f"دفتر سفارش تازه {venue.upper()}: {fresh_counts[venue]} بازار")
    if not reports and scan_successes == 0:
        message.append("خطا: دریافت داده از هیچ‌یک از دو صرافی موفق نبود؛ نتیجه این اجرا معتبر نیست.")
    elif not reports and scan_errors:
        message.append("نتیجه ناقص است؛ به‌دلیل نبود دفتر سفارش تازه برای دست‌کم یک صرافی، نمی‌توان نبود فرصت را تأیید کرد.")
    elif not reports:
        message.append("در دفترهای سفارش تازه و معتبرِ بررسی‌شده، چرخه سه‌مرحله‌ای تومانیِ واجد شرایط پیدا نشد.")
    if scan_errors:
        message.append("هشدار اعتبار داده: " + "؛ ".join(scan_errors))
    for i, item in enumerate(sorted(reports, key=lambda x: x.net_profit_pct, reverse=True)[:20], 1):
        message.append(
            f"{i}) {item.exchange.upper()} | {' → '.join(item.path)} | "
            f"{' / '.join(item.markets)} | سود خالص تخمینی: "
            f"{item.net_profit_toman:,.0f} تومان ({item.net_profit_pct:.3f}٪)"
        )
    if reports:
        message.append(
            "جمع سود اعلام نمی‌شود؛ چرخه‌ها ممکن است بازار یا دارایی مشترک داشته باشند "
            "و سودهایشان قابل جمع‌کردن نیست."
        )
        message.append("تمام ارقام صرفاً برآورد نظری‌اند؛ موجودی حساب و امکان اجرای سه سفارش تأیید نشده است.")
    try:
        send_message("\n".join(message))
        log.info("SINGLE-EXCHANGE TELEGRAM REPORT SENT")
    except Exception as exc:
        log.warning("SINGLE-EXCHANGE TELEGRAM REPORT FAILED: %s", type(exc).__name__)
    return reports


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--amount-toman", type=float, default=TRADE_AMOUNT_TOMAN)
    args = parser.parse_args()
    if args.amount_toman <= 0:
        parser.error("--amount-toman must be positive")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(args.amount_toman)


if __name__ == "__main__":
    main()
