"""One-shot, read-only independent triangular scan on Wallex and Nobitex."""
from __future__ import annotations

import argparse
import logging
import json
import math
import os
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

from config import TRADE_AMOUNT_TOMAN, MIN_PROFIT_PCT, FEE_BUY, FEE_SELL, SLIPPAGE_BPS
from live.exchanges import WallexClient, NobitexClient, wallex_bulk_snapshot_is_eligible
from live.account import WallexAccount, NobitexAccount
from live.balance_gate import free_balance
from live.single_exchange import scan_exchange_triangles
from live.cycle import (
    _nobitex_rial_book_to_toman, _top_of_book, _book_diagnostic, _wallex_stats_consistent,
)
from live.triangle_paper import simulate_triangle_paper
from live.telegram_notify import send_message

log = logging.getLogger("live.single_exchange_scan")


WALLEX_MAX_TRADE_AGE_SECONDS = 180

WALLEX_STATS_MAX_GAP_PCT = 20.0


def _bounded_price_diagnostic(value):
    """Return a short, log-safe representation of public price metadata."""
    rendered = repr(value)
    return rendered[:64]


def _filter_wallex_market_stats(books, client, max_gap_pct=WALLEX_STATS_MAX_GAP_PCT):
    """Reject Wallex depth books that disagree with official market stats."""
    accepted = {}
    rejected = []
    for symbol, book in books.items():
        try:
            constraints = client.get_market_constraints(symbol)
            invalid_fields = tuple(constraints.get("stats_invalid_fields") or ())
            # Only bid/ask stats are reference inputs to this book-consistency
            # guard. A missing/invalid lastPrice is not evidence that the
            # executable bid/ask book is malformed, so keep it diagnostic-only.
            invalid_quote_fields = tuple(
                field for field in invalid_fields if field in ("bidPrice", "askPrice")
            )
            bid, ask = _top_of_book(book)
            if invalid_quote_fields or (constraints.get("stats_invalid") and not invalid_fields):
                detail = ",".join(invalid_quote_fields) or "unknown"
                log.warning(
                    "WALLEX TRIANGLE MARKET-STATS RAW | symbol=%s reason=invalid_market_stats:%s "
                    "stats_bid_raw=%s stats_ask_raw=%s book_bid=%.16g book_ask=%.16g",
                    symbol, detail,
                    _bounded_price_diagnostic(constraints.get("stats_bid_raw", "<unavailable>")),
                    _bounded_price_diagnostic(constraints.get("stats_ask_raw", "<unavailable>")),
                    bid, ask,
                )
                rejected.append((symbol, f"invalid_market_stats:{detail}"))
                continue
            if "lastPrice" in invalid_fields:
                log.info("WALLEX TRIANGLE OPTIONAL LAST-PRICE INVALID | symbol=%s; bid/ask guard remains active",
                         symbol)
            if not _wallex_stats_consistent(
                bid, ask, constraints.get("stats_bid"),
                constraints.get("stats_ask"), max_gap_pct
            ):
                log.warning(
                    "WALLEX TRIANGLE MARKET-STATS RAW | symbol=%s reason=divergence "
                    "stats_bid_raw=%s stats_ask_raw=%s stats_bid=%.16g stats_ask=%.16g "
                    "book_bid=%.16g book_ask=%.16g book_levels=%s",
                    symbol,
                    _bounded_price_diagnostic(constraints.get("stats_bid_raw", "<unavailable>")),
                    _bounded_price_diagnostic(constraints.get("stats_ask_raw", "<unavailable>")),
                    float(constraints.get("stats_bid") or 0.0),
                    float(constraints.get("stats_ask") or 0.0),
                    bid, ask, repr(_book_diagnostic(book, limit=3))[:512],
                )
                rejected.append((symbol, "market_stats_divergence_or_invalid_book"))
                continue
            accepted[symbol] = book
        except Exception as exc:
            rejected.append((symbol, f"market_stats_unavailable:{type(exc).__name__}"))
    for symbol, reason in rejected:
        log.warning("WALLEX TRIANGLE MARKET-STATS REJECTED | symbol=%s reason=%s",
                    symbol, reason)
    log.info("WALLEX TRIANGLE MARKET-STATS | accepted=%d rejected=%d max_gap_pct=%.2f",
             len(accepted), len(rejected), max_gap_pct)
    return accepted, rejected




def _nobitex_fallback_symbols(client) -> list[str]:
    """Use Nobitex's own active-market catalogue for individual-book fallback."""
    raw_symbols = client.get_markets()
    if not isinstance(raw_symbols, (list, tuple, set)):
        raise RuntimeError("Nobitex fallback market catalogue is invalid")
    symbols = sorted({
        str(symbol).strip().upper().replace("-", "").replace("_", "")
        for symbol in raw_symbols if str(symbol).strip()
    })
    if not symbols:
        raise RuntimeError("Nobitex fallback market catalogue is empty")
    return symbols


def _wallex_individual_fallback_books(client, max_workers: int = 4, client_factory=None, symbols=None):
    """Fetch individually verified books with isolated clients and bounded concurrency.

    Each worker owns its WallexClient so last_single_depth_meta cannot race
    across symbols. Cache HIT, non-200, and malformed payloads remain rejected.
    """
    if symbols is None:
        raw_symbols = client.get_markets()
    else:
        raw_symbols = symbols
    if not isinstance(raw_symbols, (list, tuple, set)):
        raise RuntimeError("Wallex fallback market catalogue is invalid")
    symbols = sorted({
        str(symbol).strip().upper().replace("-", "").replace("_", "")
        for symbol in raw_symbols if str(symbol).strip()
    })
    if not symbols:
        raise RuntimeError("Wallex fallback market catalogue is empty")

    try:
        workers = max(1, min(int(max_workers), 8))
    except (TypeError, ValueError):
        workers = 4
    factory = client_factory or getattr(client, "new_depth_client", None) or WallexClient
    started = time.monotonic()
    accepted = {}
    rejected = 0
    cache_hits = 0
    http_errors = 0
    invalid_books = 0
    other_errors = 0
    reasons = {}

    def fetch_one(symbol):
        worker_client = factory()
        try:
            payload = worker_client.get_depth(symbol)
            meta = dict(getattr(worker_client, "last_single_depth_meta", {}) or {})
            return symbol, payload, meta, None
        except Exception as exc:
            meta = dict(getattr(worker_client, "last_single_depth_meta", {}) or {})
            return symbol, None, meta, exc

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="wallex-depth") as pool:
        futures = {pool.submit(fetch_one, symbol): symbol for symbol in symbols}
        for future in as_completed(futures):
            symbol, payload, meta, error = future.result()
            status = meta.get("response_status")
            cache_status = str(meta.get("cache_status") or "").strip().upper()
            if error is not None:
                rejected += 1
                if cache_status == "HIT":
                    cache_hits += 1
                    reason = "cache_hit"
                elif status is not None and status != 200:
                    http_errors += 1
                    reason = f"http_{status}"
                else:
                    other_errors += 1
                    reason = type(error).__name__
                reasons[reason] = reasons.get(reason, 0) + 1
                continue
            # An absent cache header is not proof of freshness. Accept only
            # an explicit MISS; reject HIT, UNKNOWN, and every other status.
            if status != 200 or cache_status != "MISS":
                rejected += 1
                if cache_status == "HIT":
                    cache_hits += 1
                    reason = "cache_hit"
                elif status != 200:
                    http_errors += 1
                    reason = f"http_{status}"
                else:
                    other_errors += 1
                    reason = f"cache_status_{cache_status or 'UNKNOWN'}"
                reasons[reason] = reasons.get(reason, 0) + 1
                continue
            if not isinstance(payload, dict) or payload.get("success") is not True:
                rejected += 1
                invalid_books += 1
                reasons["invalid_payload"] = reasons.get("invalid_payload", 0) + 1
                continue
            result = payload.get("result", payload.get("data"))
            if not isinstance(result, dict):
                rejected += 1
                invalid_books += 1
                reasons["missing_book"] = reasons.get("missing_book", 0) + 1
                continue
            accepted[symbol] = result

    elapsed = max(0.0, time.monotonic() - started)
    summary = {
        "catalogue": len(symbols), "accepted": len(accepted), "rejected": rejected,
        "cache_hits": cache_hits, "http_errors": http_errors,
        "invalid_books": invalid_books, "other_errors": other_errors,
        "workers": workers, "elapsed_seconds": round(elapsed, 2),
        "rejection_reasons": dict(reasons),
    }
    client.last_triangle_book_meta = summary
    log.warning(
        "WALLEX INDIVIDUAL-BOOK FALLBACK | catalogue=%d accepted=%d rejected=%d "
        "cache_hits=%d http_errors=%d invalid_books=%d other_errors=%d "
        "workers=%d elapsed_seconds=%.2f rejection_reasons=%s",
        len(symbols), len(accepted), rejected, cache_hits, http_errors,
        invalid_books, other_errors, workers, elapsed, reasons
    )
    if not accepted:
        raise RuntimeError("Wallex individual fallback returned no verified non-cache-HIT books")
    return accepted



def _wallex_books_for_triangle_scan(client):
    """Select only an eligible bulk snapshot or individually checked replacement books."""
    bulk_error = None
    try:
        books = client.get_all_depths()
    except Exception as exc:
        bulk_error = exc
        books = {}

    snapshot_meta = getattr(client, "last_depth_snapshot_meta", {}) or {}
    snapshot_ok, snapshot_reason = wallex_bulk_snapshot_is_eligible(
        snapshot_meta, WALLEX_MAX_TRADE_AGE_SECONDS
    )
    if not snapshot_ok:
        if bulk_error is not None:
            log.warning("WALLEX TRIANGLE BULK UNAVAILABLE | error=%s",
                        type(bulk_error).__name__)
        log.warning(
            "WALLEX TRIANGLE BULK SNAPSHOT REJECTED | reason=%s; "
            "switching to individually checked non-cache-HIT books",
            snapshot_reason
        )
        books = _wallex_individual_fallback_books(client)
        client.last_triangle_book_source = "individual_fallback"
        return books

    client.last_triangle_book_source = "eligible_bulk"
    log.info("WALLEX TRIANGLE BULK SNAPSHOT ACCEPTED | %s", snapshot_reason)
    return books


def _filter_fresh_wallex_triangles(candidates, wallex, max_age_seconds=WALLEX_MAX_TRADE_AGE_SECONDS):
    """Keep only triangles whose three Wallex legs have recent, valid public trades.

    A bulk order-book response has no exchange timestamp, so its local receipt
    time is not sufficient evidence of freshness. Missing/invalid trade data
    fails closed. Per-symbol timestamps are cached within this scan.
    """
    trade_stamps = {}
    accepted = []
    rejected = []
    for item in candidates:
        stale_reason = None
        for symbol in item.markets:
            if symbol not in trade_stamps:
                try:
                    trade_stamps[symbol] = wallex.get_latest_trade_timestamp(symbol)
                except Exception as exc:
                    trade_stamps[symbol] = None
                    log.warning("WALLEX TRIANGLE FRESHNESS UNAVAILABLE %s: %s",
                                symbol, type(exc).__name__)
            stamp = trade_stamps[symbol]
            if stamp is None:
                stale_reason = f"{symbol}:timestamp_unavailable"
                break
            try:
                numeric_stamp = float(stamp)
                age = time.time() - numeric_stamp
            except (TypeError, ValueError, OverflowError):
                stale_reason = f"{symbol}:invalid_timestamp"
                break
            if not math.isfinite(numeric_stamp) or not math.isfinite(age):
                stale_reason = f"{symbol}:invalid_timestamp"
                break
            if age < -30 or age > max_age_seconds:
                stale_reason = f"{symbol}:age_seconds={age:.1f}"
                break
        if stale_reason is None:
            accepted.append(item)
        else:
            rejected.append((item, stale_reason))
            log.warning("STALE WALLEX TRIANGLE SUPPRESSED | markets=%s reason=%s",
                        " / ".join(item.markets), stale_reason)
    return accepted, rejected


def _scan_fresh_wallex_triangles(name, books, capital_toman, fee_buy, fee_sell,
                                 client, target_count=15, initial_limit=5000,
                                 max_limit=100000, include_rejected=False):
    """Scan ranked profit candidates in expanding windows with a hard resource cap."""
    if target_count <= 0 or initial_limit <= 0 or max_limit < initial_limit:
        raise ValueError("invalid Wallex candidate scan limits")
    candidate_limit = initial_limit
    previous_count = 0
    fresh_candidates = []
    stale_count = 0
    stale_candidates = []
    while True:
        candidates = scan_exchange_triangles(
            name, books, capital_toman, min_profit_pct=MIN_PROFIT_PCT,
            fee_buy=fee_buy, fee_sell=fee_sell, max_results=candidate_limit
        )
        new_candidates = candidates[previous_count:]
        fresh_batch, stale_batch = _filter_fresh_wallex_triangles(new_candidates, client)
        fresh_candidates.extend(fresh_batch)
        stale_count += len(stale_batch)
        stale_candidates.extend(stale_batch)
        if len(fresh_candidates) >= target_count or len(candidates) < candidate_limit:
            break
        if candidate_limit >= max_limit:
            log.warning(
                "WALLEX TRIANGLE CANDIDATE CAP REACHED | cap=%d fresh=%d target=%d",
                max_limit, len(fresh_candidates), target_count
            )
            break
        previous_count = len(candidates)
        candidate_limit = min(candidate_limit * 2, max_limit)
    result = (fresh_candidates[:target_count], len(candidates), stale_count)
    return (*result, stale_candidates) if include_rejected else result


def _stale_triangle_report_lines(venue: str, rejected) -> list[str]:
    """Format freshness-rejected profit candidates as diagnostics, never opportunities."""
    lines = []
    for item, reason in rejected:
        lines.append(
            f"- {venue.upper()} | {' → '.join(item.path)} | "
            f"{' / '.join(item.markets)} | سود خالص تخمینی پیش از رد تازگی: "
            f"{item.net_profit_toman:,.0f} تومان ({item.net_profit_pct:.3f}٪) | علت رد: {reason} | غیرقابل معامله"
        )
    return lines


def _paper_fee_report_lines(result: dict) -> list[str]:
    """Format indicative per-leg paper fees; never describe them as actual charges."""
    lines = ["   جزئیات کارمزد زیر برآورد شبیه‌سازی است، نه کارمزد واقعی معامله:"]
    for leg_index, leg in enumerate(result.get("legs", []), start=1):
        try:
            fee_rate = float(leg.get("fee_rate", 0.0))
            fee_amount = float(leg.get("fee_amount", 0.0))
        except (TypeError, ValueError, OverflowError):
            lines.append(f"   مرحله {leg_index}: جزئیات کارمزد نامعتبر/ناموجود")
            continue
        if not (math.isfinite(fee_rate) and math.isfinite(fee_amount)
                and fee_rate >= 0 and fee_amount >= 0):
            lines.append(f"   مرحله {leg_index}: جزئیات کارمزد نامعتبر/ناموجود")
            continue
        lines.append(
            f"   مرحله {leg_index} | {leg.get('market', 'نامشخص')} "
            f"| {leg.get('side', 'نامشخص')} | نرخ کارمزد: {fee_rate * 100:.4f}٪ "
            f"| مبلغ: {fee_amount:.12g} {leg.get('fee_asset', 'واحد نامشخص')}"
        )
    return lines


def _split_report_message(message: str, limit: int = 3800) -> list[str]:
    """Split long Telegram reports at line boundaries without dropping diagnostics."""
    if len(message) <= limit:
        return [message]
    chunks = []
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
    age = now - stamp
    return math.isfinite(stamp) and math.isfinite(age) and -30 <= age <= 180



def _send_success_heartbeat(fresh_counts: dict, scan_successes: int, scan_errors: list, reports: list, stale_triangles: dict) -> bool:
    """Send a throttled Telegram heartbeat only after both venues scan cleanly."""
    if scan_successes != 2 or scan_errors or reports or any(stale_triangles.values()):
        return False
    if not os.getenv("TELEGRAM_BOT_TOKEN", "").strip() or not os.getenv("TELEGRAM_CHAT_ID", "").strip():
        log.info("SINGLE-EXCHANGE HEARTBEAT SKIPPED | reason=telegram_not_configured")
        return False
    state_path = Path(os.getenv("SINGLE_EXCHANGE_HEARTBEAT_STATE", "data/single-exchange-heartbeat.json"))
    interval = max(900, int(os.getenv("SINGLE_EXCHANGE_HEARTBEAT_SECONDS", "3600")))
    now = int(time.time())
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("heartbeat state is not an object")
        last_sent = int(state.get("last_sent_at", 0))
    except FileNotFoundError:
        last_sent = 0
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        log.warning("SINGLE-EXCHANGE HEARTBEAT SKIPPED | reason=state_unavailable")
        return False
    if now - last_sent < interval:
        log.info("SINGLE-EXCHANGE HEARTBEAT SKIPPED | reason=throttled remaining_seconds=%d", interval - (now - last_sent))
        return False
    message = (
        "🟢 وضعیت اسکن آربیتراژ تک‌صرافی\n"
        "هر دو صرافی با موفقیت بررسی شدند؛ خطای دریافت/اعتبارسنجی گزارش نشد.\n"
        f"بازارهای معتبر والکس: {int(fresh_counts.get('wallex', 0))}\n"
        f"بازارهای معتبر نوبیتکس: {int(fresh_counts.get('nobitex', 0))}\n"
        f"حداقل سود خالص: {MIN_PROFIT_PCT:.3f}٪\n"
        "در این اجرا فرصت واجد شرایطی پیدا نشد.\n"
        "حالت فقط‌خواندنی و PAPER است؛ هیچ سفارش واقعی ارسال نمی‌شود."
    )
    try:
        send_message(message)
    except Exception as exc:
        log.warning("SINGLE-EXCHANGE HEARTBEAT FAILED: %s", type(exc).__name__)
        return False
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = state_path.with_name(state_path.name + ".tmp")
        temporary.write_text(json.dumps({"last_sent_at": now}), encoding="utf-8")
        temporary.replace(state_path)
    except OSError as exc:
        log.warning("SINGLE-EXCHANGE HEARTBEAT STATE SAVE FAILED: %s", type(exc).__name__)
        return False
    log.info("SINGLE-EXCHANGE HEARTBEAT SENT | interval_seconds=%d", interval)
    return True

def run(amount_toman: float) -> list:
    reports = []
    scan_successes = 0
    scan_errors = []
    fresh_counts = {}
    near_misses = {}
    stale_triangles = {}
    paper_results = []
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
            # Do not expose exact wallet balances in GitHub Actions logs.
            log.info("TRIANGLE CAPITAL | venue=%s requested=%.0f free_balance=available sized_to_request=%s",
                     name, amount_toman, capital_toman >= float(amount_toman))
            fee_buy, fee_sell = FEE_BUY, FEE_SELL
            fee_schedule = None
            if name == "wallex":
                try:
                    fee_ceiling, fee_markets = account.taker_fee_ceiling()
                    fee_buy = fee_sell = fee_ceiling
                    log.info("TRIANGLE FEES | venue=wallex source=authenticated_account_api "
                             "taker_fee_ceiling=%.6f markets=%d", fee_ceiling, fee_markets)
                except Exception as fee_exc:
                    log.warning("TRIANGLE FEES | venue=wallex source=conservative_config_fallback "
                                "reason=%s fee_buy=%.6f fee_sell=%.6f",
                                type(fee_exc).__name__, fee_buy, fee_sell)
            else:
                # Nobitex's published base-tier taker schedule differs by quote
                # market: Toman and USDT. The scanner crosses the book on every
                # leg, so use taker rates and keep the base tier as a conservative
                # assumption until the account's exact tier is independently known.
                fee_schedule = {
                    "TMN": (0.0025, 0.0025),
                    "USDT": (0.0013, 0.0013),
                }
                log.info("TRIANGLE FEES | venue=nobitex source=official_base_tier_taker_schedule "
                         "toman_buy=%.6f toman_sell=%.6f usdt_buy=%.6f usdt_sell=%.6f",
                         fee_schedule["TMN"][0], fee_schedule["TMN"][1],
                         fee_schedule["USDT"][0], fee_schedule["USDT"][1])
            if name == "wallex":
                books = _wallex_books_for_triangle_scan(client)
                books, stats_rejected = _filter_wallex_market_stats(books, client)
                if stats_rejected:
                    log.warning("WALLEX TRIANGLE MARKET-STATS FILTER | rejected=%d",
                                len(stats_rejected))
            else:
                try:
                    books = client.get_all_depths()
                except Exception as exc:
                    # Nobitex individual books must still pass exchange lastUpdate.
                    candidate_symbols = _nobitex_fallback_symbols(client)
                    log.warning(
                        "NOBITEX TRIANGLE BULK BOOKS UNAVAILABLE; trying individual "
                        "books for %d Nobitex-listed symbols: %s: %s",
                        len(candidate_symbols), type(exc).__name__, str(exc)[:180],
                    )
                    books = client.get_depths(candidate_symbols)
            scan_successes += 1
            now = time.time()
            if name == "nobitex":
                raw_count = len(books)
                samples = []
                for symbol, book in list(books.items())[:5]:
                    raw_stamp = book.get("lastUpdate") if isinstance(book, dict) else None
                    samples.append(f"{symbol}:{type(raw_stamp).__name__}:{str(raw_stamp)[:48]}:fresh={_fresh_nobitex(book, now)}")
                log.info("NOBITEX FRESHNESS DIAGNOSTIC | now=%.3f raw_books=%d samples=%s",
                         now, raw_count, " ; ".join(samples))
                books = {s: b for s, b in books.items() if _fresh_nobitex(b, now)}
                if not books:
                    scan_errors.append(
                        f"nobitex: no fresh order books passed timestamp validation (0/{raw_count})"
                    )
            else:
                # Official Wallex /v2/depth/all response contains no per-book
                # timestamp. The separate /v1/trades endpoint may legitimately
                # return an empty list for quiet markets; that is not proof that
                # the order book itself is stale. Record when this bulk snapshot
                # was received, then let the triangle engine reject invalid,
                # crossed, empty, wide-spread, or insufficient-depth books.
                source = getattr(client, "last_triangle_book_source", "unknown")
                if source == "individual_fallback":
                    # The bulk request was rejected; its HIT metadata must not
                    # be presented as if it described the individually fetched
                    # books. The fallback summary aggregates every worker.
                    fallback = getattr(client, "last_triangle_book_meta", {}) or {}
                    log.info(
                        "WALLEX BOOK SOURCE | source=individual_fallback received_at=%.3f "
                        "books=%d catalogue=%s individual_accepted=%s individual_rejected=%s "
                        "individual_cache_hits=%s individual_http_errors=%s "
                        "individual_invalid_books=%s individual_other_errors=%s "
                        "individual_elapsed_seconds=%s bulk_snapshot_rejected=true",
                        now, len(books), fallback.get("catalogue", "unknown"),
                        fallback.get("accepted", "unknown"), fallback.get("rejected", "unknown"),
                        fallback.get("cache_hits", "unknown"), fallback.get("http_errors", "unknown"),
                        fallback.get("invalid_books", "unknown"), fallback.get("other_errors", "unknown"),
                        fallback.get("elapsed_seconds", "unknown"),
                    )
                else:
                    snapshot_meta = getattr(client, "last_depth_snapshot_meta", {}) or {}
                    age_lower = snapshot_meta.get("response_age_lower_bound_seconds")
                    age_upper = snapshot_meta.get("response_age_upper_bound_seconds")
                    date_delta = snapshot_meta.get("date_delta_seconds")
                    elapsed = snapshot_meta.get("request_elapsed_seconds")
                    log.info(
                        "WALLEX BOOK SOURCE | source=%s received_at=%.3f books=%d "
                        "exchange_timestamp=not_provided status=%s date_header=%s "
                        "date_delta_seconds=%s age_header=%s response_age_bounds=%s..%s "
                        "request_elapsed_seconds=%s cache_control=%s cache_status=%s "
                        "request_cache_bypass=%s",
                        source, now, len(books), snapshot_meta.get("response_status"),
                        snapshot_meta.get("date_header") or "missing",
                        f"{date_delta:.3f}" if isinstance(date_delta, (int, float)) else "unknown",
                        snapshot_meta.get("age_header_seconds"),
                        f"{age_lower:.3f}" if isinstance(age_lower, (int, float)) else "unknown",
                        f"{age_upper:.3f}" if isinstance(age_upper, (int, float)) else "unknown",
                        f"{elapsed:.3f}" if isinstance(elapsed, (int, float)) else "unknown",
                        snapshot_meta.get("cache_control") or "missing",
                        snapshot_meta.get("cache_status") or "missing",
                        snapshot_meta.get("request_cache_bypass", False),
                    )
            fresh_counts[name] = len(books)
            if name == "wallex":
                # The bulk depth endpoint has no exchange timestamp. Validate
                # each leg of every candidate triangle against recent public
                # trade timestamps before it can appear as an opportunity.
                # Enumerate a broad set of profit-qualified triangles first.
                # Only those candidates need the per-symbol recent-trade check;
                # this avoids dozens of REST calls for obviously unprofitable paths.
                # Expand the ranked window so stale high-ranked paths cannot
                # hide fresh opportunities beyond an arbitrary first-page limit.
                found, candidate_count, stale_count, rejected_freshness = _scan_fresh_wallex_triangles(
                    name, books, capital_toman, fee_buy, fee_sell, client,
                    include_rejected=True
                )
                if not found:
                    # Near-misses are diagnostics only, never surfaced as opportunities.
                    near_misses[name] = scan_exchange_triangles(
                        name, books, capital_toman, min_profit_pct=-100.0,
                        fee_buy=fee_buy, fee_sell=fee_sell, max_results=3
                    )
                stale_triangles[name] = rejected_freshness
                log.info("WALLEX TRIANGLE FRESHNESS | profit_candidates=%d fresh=%d stale=%d max_age_seconds=%d",
                         candidate_count, len(found), stale_count,
                         WALLEX_MAX_TRADE_AGE_SECONDS)
            else:
                found = scan_exchange_triangles(
                    name, books, capital_toman, MIN_PROFIT_PCT,
                    fee_buy=fee_buy, fee_sell=fee_sell, fee_schedule=fee_schedule
                )
                if not found:
                    # Diagnostic-only pass: never promoted to opportunities.
                    candidates = scan_exchange_triangles(
                        name, books, capital_toman, min_profit_pct=-100.0,
                        fee_buy=fee_buy, fee_sell=fee_sell,
                        fee_schedule=fee_schedule
                    )
                    near_misses[name] = candidates[:3]
            log.info("SINGLE-EXCHANGE TRIANGLES | venue=%s accepted_books=%d qualified=%d",
                     name, len(books), len(found))
            if found:
                paper_books = books
                if name == "nobitex":
                    paper_books = {
                        symbol: (_nobitex_rial_book_to_toman(book)
                                 if str(symbol).upper().endswith("TMN") else book)
                        for symbol, book in books.items()
                    }
                paper_result = simulate_triangle_paper(
                    found[0], paper_books, fee_buy=fee_buy, fee_sell=fee_sell,
                    slippage_bps=SLIPPAGE_BPS, fee_schedule=fee_schedule,
                    execution_id=f"{int(time.time())}-{name}",
                )
                if paper_result.get("executed"):
                    paper_results.append(paper_result)
                    log.info(
                        "TRIANGLE PAPER EXECUTED | venue=%s path=%s legs=%d pnl=%.4f TOMAN duplicate=%s",
                        name, " -> ".join(found[0].path),
                        len(paper_result.get("legs", [])),
                        paper_result.get("paper_pnl_toman", 0.0),
                        paper_result.get("duplicate", False),
                    )
                    for leg_index, leg in enumerate(paper_result.get("legs", []), start=1):
                        log.info(
                            "TRIANGLE PAPER LEG FEE | venue=%s leg=%d market=%s side=%s "
                            "fee_rate=%.6f fee_amount=%.12g fee_asset=%s",
                            name, leg_index, leg.get("market", "unknown"),
                            leg.get("side", "unknown"),
                            float(leg.get("fee_rate", 0.0)),
                            float(leg.get("fee_amount", 0.0)),
                            leg.get("fee_asset", "unknown"),
                        )
                else:
                    log.warning("TRIANGLE PAPER NOT EXECUTED | venue=%s reason=%s",
                                name, paper_result.get("error", "unknown"))
            for item in near_misses.get(name, []):
                log.info(
                    "TRIANGLE NEAR-MISS | venue=%s path=%s markets=%s "
                    "net=%.0f TOMAN pct=%.4f threshold=%.4f",
                    name, " -> ".join(item.path), " / ".join(item.markets),
                    item.net_profit_toman, item.net_profit_pct, MIN_PROFIT_PCT,
                )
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
        "حالت: فقط خواندن بازار + شبیه‌سازی PAPER؛ ثبت سفارش واقعی قفل است.",
    ]
    if paper_results:
        for result in paper_results:
            message.append(
                f"🧪 PAPER سه‌مرحله‌ای {result['exchange'].upper()}: "
                f"{' → '.join(result['path'])} | سود/زیان شبیه‌سازی: "
                f"{result['paper_pnl_toman']:,.0f} تومان | ۳ مرحله ثبت و تطبیق شد."
            )
            message.extend(_paper_fee_report_lines(result))
    else:
        message.append("در این اجرا هیچ چرخه‌ای برای شبیه‌سازی PAPER واجد شرایط نشد.")
    for venue in ("wallex", "nobitex"):
        if venue in fresh_counts:
            message.append(f"دفتر سفارش بررسی‌شده {venue.upper()}: {fresh_counts[venue]} بازار")
    if not reports and scan_successes == 0:
        message.append("خطا: دریافت داده از هیچ‌یک از دو صرافی موفق نبود؛ نتیجه این اجرا معتبر نیست.")
    elif not reports and scan_errors:
        message.append("نتیجه ناقص است؛ به‌دلیل نبود دفتر سفارش تازه برای دست‌کم یک صرافی، نمی‌توان نبود فرصت را تأیید کرد.")
    elif not reports:
        message.append("در دفترهای سفارش دریافت‌شده و معتبرِ بررسی‌شده، چرخه سه‌مرحله‌ای تومانیِ واجد شرایط پیدا نشد.")
    if scan_errors:
        message.append("هشدار اعتبار داده: " + "؛ ".join(scan_errors))
    if stale_triangles:
        for venue in ("wallex", "nobitex"):
            rejected = stale_triangles.get(venue, [])
            if rejected:
                message.append(
                    f"⛔ چرخه‌های دارای سود محاسباتی که به‌علت تازگی معامله رد شدند ({venue.upper()})؛ "
                    "این موارد فرصت قابل معامله نیستند:"
                )
                message.extend(_stale_triangle_report_lines(venue, rejected))
    if not reports and near_misses:
        message.append("🔎 بهترین چرخه‌های محاسبه‌شده زیر آستانه سود (صرفاً تشخیصی؛ غیرقابل معامله):")
        for venue in ("wallex", "nobitex"):
            for item in near_misses.get(venue, []):
                message.append(
                    f"- {venue.upper()} | {' → '.join(item.path)} | "
                    f"{' / '.join(item.markets)} | سود/زیان خالص تخمینی: "
                    f"{item.net_profit_toman:,.0f} تومان ({item.net_profit_pct:.3f}٪)"
                )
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
    # Avoid sending an empty/no-error heartbeat every five minutes.
    # Notify Telegram only for qualified opportunities or actionable scan errors.
    if reports or scan_errors or any(stale_triangles.values()):
        try:
            parts = _split_report_message("\n".join(message))
            for part_index, part in enumerate(parts, 1):
                if len(parts) > 1:
                    part = f"📄 بخش {part_index} از {len(parts)}\n" + part
                send_message(part)
            log.info("SINGLE-EXCHANGE TELEGRAM REPORT SENT | parts=%d stale_triangles=%d",
                     len(parts), sum(len(rows) for rows in stale_triangles.values()))
        except Exception as exc:
            log.warning("SINGLE-EXCHANGE TELEGRAM REPORT FAILED: %s", type(exc).__name__)
    else:
        log.info("SINGLE-EXCHANGE TELEGRAM REPORT SKIPPED | reason=no_opportunity_no_errors")
        _send_success_heartbeat(fresh_counts, scan_successes, scan_errors, reports, stale_triangles)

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
