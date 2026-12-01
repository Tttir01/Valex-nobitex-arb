"""One-shot, read-only independent triangular scan on Wallex and Nobitex."""
from __future__ import annotations

import argparse
import logging
import time

from config import TRADE_AMOUNT_TOMAN, MIN_PROFIT_PCT
from live.exchanges import WallexClient, NobitexClient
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
    now = time.time()
    reports = []
    for name, client in (("wallex", WallexClient()), ("nobitex", NobitexClient())):
        try:
            books = client.get_all_depths()
            if name == "nobitex":
                books = {s: b for s, b in books.items() if _fresh_nobitex(b, now)}
            else:
                # Wallex bulk books lack per-book timestamps. Check a bounded,
                # Toman-first sample against recent public trades (max 40 calls).
                # Validate a bounded Toman-first sample concurrently. Sequential
                # 10-second HTTP timeouts across 40 symbols could stall the workflow
                # for several minutes; bounded workers keep the scan predictable.
                from concurrent.futures import ThreadPoolExecutor, as_completed
                eligible = {}
                symbols = sorted(books, key=lambda s: (not s.endswith("TMN"), s))[:40]
                def check_symbol(symbol):
                    try:
                        stamp = client.get_latest_trade_timestamp(symbol)
                        return symbol, stamp if -30 <= now - stamp <= 300 else None
                    except Exception:
                        return symbol, None
                with ThreadPoolExecutor(max_workers=8) as pool:
                    futures = [pool.submit(check_symbol, symbol) for symbol in symbols]
                    for future in as_completed(futures):
                        symbol, stamp = future.result()
                        if stamp is not None:
                            eligible[symbol] = books[symbol]
                books = eligible
            found = scan_exchange_triangles(name, books, amount_toman, MIN_PROFIT_PCT)
            log.info("SINGLE-EXCHANGE TRIANGLES | venue=%s fresh_books=%d qualified=%d",
                     name, len(books), len(found))
            for item in found[:15]:
                log.info("TRIANGLE | venue=%s path=%s markets=%s start=%.0f final=%.0f net=%.0f TOMAN pct=%.4f",
                         name, " -> ".join(item.path), " / ".join(item.markets),
                         item.start_toman, item.final_toman, item.net_profit_toman,
                         item.net_profit_pct)
            reports.extend(found[:15])
        except Exception as exc:
            log.exception("SINGLE-EXCHANGE SCAN FAILED | venue=%s error=%s", name, type(exc).__name__)

    message = [
        "🔺 گزارش آربیتراژ تک‌صرافی والکس و نوبیتکس",
        f"سرمایه مبنا: {amount_toman:,.0f} تومان | حداقل سود خالص: {MIN_PROFIT_PCT:.3f}٪",
        "حالت: فقط خواندن بازار و محاسبه؛ هیچ سفارشی ثبت نشده است.",
    ]
    if not reports:
        message.append("در این اسکن چرخه سه‌مرحله‌ای تومانیِ واجد شرایط پیدا نشد.")
    else:
        for i, item in enumerate(sorted(reports, key=lambda x: x.net_profit_pct, reverse=True)[:20], 1):
            message.append(
                f"{i}) {item.exchange.upper()} | {' → '.join(item.path)} | "
                f"{' / '.join(item.markets)} | سود خالص تخمینی: "
                f"{item.net_profit_toman:,.0f} تومان ({item.net_profit_pct:.3f}٪)"
            )
        message.append(
            f"مجموع سود تخمینی فرصت‌های نمایش‌داده‌شده: "
            f"{sum(x.net_profit_toman for x in reports):,.0f} تومان"
        )
        message.append("توجه: فرصت‌ها ممکن است هم‌پوشان باشند و سود تحقق‌یافته نیست.")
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
