"""One-shot, read-only independent triangular scan on Wallex and Nobitex."""
from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime, timezone

from config import TRADE_AMOUNT_TOMAN, MIN_PROFIT_PCT
from live.exchanges import WallexClient, NobitexClient
from live.single_exchange import scan_exchange_triangles
from live.telegram_notify import send_message

log = logging.getLogger("live.single_exchange_scan")


def _fresh_nobitex(book: dict, now: float) -> bool:
    raw = book.get("lastUpdate")
    try:
        stamp = float(raw)
        if stamp > 10_000_000_000:
            stamp /= 1000.0
        age = now - stamp
        return -30 <= age <= 180
    except (TypeError, ValueError):
        return False


def run(amount_toman: float) -> list:
    now = time.time()
    reports = []
    for name, client in (("wallex", WallexClient()), ("nobitex", NobitexClient())):
        try:
            books = client.get_all_depths()
            if name == "nobitex":
                books = {s: b for s, b in books.items() if _fresh_nobitex(b, now)}
            else:
                # Wallex bulk books do not carry a trustworthy per-book timestamp.
                # Require a recent public trade proxy, capped to 120 Toman markets.
                eligible = {}
                toman_symbols = [s for s in books if s.endswith("TMN")]
                for symbol in toman_symbols[:120]:
                    try:
                        stamp = client.get_latest_trade_timestamp(symbol)
                        if -30 <= now - stamp <= 300:
                            eligible[symbol] = books[symbol]
                    except Exception:
                        continue
                books = {**{s: b for s, b in books.items() if not s.endswith("TMN")}, **eligible}
            found = scan_exchange_triangles(name, books, amount_toman, MIN_PROFIT_PCT)
            log.info("SINGLE-EXCHANGE TRIANGLES | venue=%s books=%d fresh=%d qualified=%d",
                     name, len(books), len(books), len(found))
            for item in found[:15]:
                log.info("TRIANGLE | venue=%s path=%s markets=%s start=%.0f final=%.0f net=%.0f TOMAN pct=%.4f",
                         name, " -> ".join(item.path), " / ".join(item.markets),
                         item.start_toman, item.final_toman, item.net_profit_toman,
                         item.net_profit_pct)
            reports.extend(found[:15])
        except Exception as exc:
            log.exception("SINGLE-EXCHANGE SCAN FAILED | venue=%s error=%s", name, type(exc).__name__)

    token_message = [
        "🔺 گزارش آربیتراژ تک‌صرافی والکس و نوبیتکس",
        f"سرمایه مبنا: {amount_toman:,.0f} تومان | حداقل سود خالص: {MIN_PROFIT_PCT:.3f}٪",
        "حالت: فقط خواندن بازار و محاسبه؛ هیچ سفارشی ثبت نشده است.",
    ]
    if not reports:
        token_message.append("در این اسکن چرخه سه‌مرحله‌ای تومانیِ واجد شرایط پیدا نشد.")
    else:
        for i, item in enumerate(sorted(reports, key=lambda x: x.net_profit_pct, reverse=True)[:20], 1):
            token_message.append(
                f"{i}) {item.exchange.upper()} | {' → '.join(item.path)} | "
                f"{' / '.join(item.markets)} | سود خالص تخمینی: "
                f"{item.net_profit_toman:,.0f} تومان ({item.net_profit_pct:.3f}٪)"
            )
        total = sum(x.net_profit_toman for x in reports)
        token_message.append(f"مجموع سود تخمینی فرصت‌های نمایش‌داده‌شده: {total:,.0f} تومان")
        token_message.append("توجه: فرصت‌ها ممکن است هم‌پوشان باشند و سود تحقق‌یافته نیست.")
    try:
        send_message("\n".join(token_message))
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
