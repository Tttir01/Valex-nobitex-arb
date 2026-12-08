"""Production-path read-only bulk depth diagnostic for XPLTMN and ZILTMN."""
from __future__ import annotations
import json
import hashlib
import time
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.error import URLError

WALLEX = "https://api.wallex.ir"
NOBITEX = "https://apiv2.nobitex.ir"
SYMBOLS = ("XPLTMN", "ZILTMN")
TIMEOUT = 15
PAPER_BUDGET_TOMAN = 350_000.0
FEE = 0.0025
SLIPPAGE_BPS = 20
TRANSFER_COST = 0.003


def get_json(url: str) -> dict:
    req = Request(url, headers={"Accept": "application/json",
                                "User-Agent": "ValexNobitexReadOnlyDepthCheck/1.0"})
    last_error = None
    for attempt in range(3):
        try:
            with urlopen(req, timeout=TIMEOUT) as response:
                return json.loads(response.read())
        except (URLError, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"GET failed after 3 attempts: {type(last_error).__name__}: {last_error}")


def get_json_with_headers(url: str):
    req = Request(url, headers={"Accept": "application/json",
                                "User-Agent": "ValexNobitexReadOnlyDepthCheck/1.1",
                                "Cache-Control": "no-cache", "Pragma": "no-cache"})
    with urlopen(req, timeout=TIMEOUT) as response:
        payload = json.loads(response.read())
        headers = {key.lower(): response.headers.get(key) for key in
                   ("Date", "Age", "ETag", "Last-Modified", "Cache-Control",
                    "Via", "X-Cache", "CF-Cache-Status")}
    return payload, headers


def px_qty(level):
    try:
        if isinstance(level, dict):
            price = float(level.get("price", level.get("rate", 0)) or 0)
            qty = float(level.get("quantity", level.get("amount", level.get("volume", level.get("qty", 0)))) or 0)
        else:
            price, qty = float(level[0]), float(level[1])
        return price, qty
    except (TypeError, ValueError, IndexError):
        return 0.0, 0.0


def levels(book, side, rial_to_toman=False):
    raw = book.get(side) or book.get(side[:-1]) or []
    if isinstance(raw, dict):
        raw = [raw]
    out = []
    for item in raw if isinstance(raw, list) else []:
        price, qty = px_qty(item)
        if rial_to_toman:
            price /= 10.0
        if price > 0 and qty > 0:
            out.append((price, qty))
    return sorted(out, key=lambda x: x[0], reverse=(side == "bids"))


def top(book, rial_to_toman=False):
    bids = levels(book, "bids", rial_to_toman)
    asks = levels(book, "asks", rial_to_toman)
    return (bids[0][0] if bids else 0.0, asks[0][0] if asks else 0.0)


def buy_quote(asks, budget):
    remaining, qty, spent = budget, 0.0, 0.0
    for price, available in asks:
        take = min(available, remaining / price)
        if take <= 0:
            continue
        cost = take * price
        qty += take
        spent += cost
        remaining -= cost
        if remaining <= max(1e-7, budget * 1e-10):
            return {"filled": True, "spent_toman": spent, "base_qty": qty}
    return {"filled": False, "spent_toman": spent, "base_qty": qty,
            "unfilled_toman": max(0.0, remaining)}


def sell_base(bids, qty):
    remaining, proceeds = qty, 0.0
    for price, available in bids:
        take = min(available, remaining)
        proceeds += take * price
        remaining -= take
        if remaining <= max(1e-12, qty * 1e-10):
            return {"filled": True, "proceeds_toman": proceeds}
    return {"filled": False, "proceeds_toman": proceeds,
            "unfilled_base_qty": max(0.0, remaining)}


def simulate_direction(buy_book, sell_book, rial_buy=False, rial_sell=False):
    buy = buy_quote(levels(buy_book, "asks", rial_buy), PAPER_BUDGET_TOMAN)
    if not buy["filled"]:
        return {"fully_executable": False, "buy": buy}
    sell = sell_base(levels(sell_book, "bids", rial_sell), buy["base_qty"])
    if not sell["filled"]:
        return {"fully_executable": False, "buy": buy, "sell": sell}
    spent, proceeds = buy["spent_toman"], sell["proceeds_toman"]
    net = (proceeds - spent - spent*FEE - proceeds*FEE
           - (spent+proceeds)*SLIPPAGE_BPS/10000 - spent*TRANSFER_COST)
    return {"fully_executable": True, "spent_toman": round(spent, 2),
            "base_qty": round(buy["base_qty"], 8), "proceeds_toman": round(proceeds, 2),
            "gross_profit_toman": round(proceeds-spent, 2),
            "estimated_net_profit_toman": round(net, 2),
            "estimated_net_profit_pct": round(net/spent*100, 4),
            "assumptions": "0.25% fee per side, 0.20% slippage allowance per side, 0.30% transfer cost"}


def stamp_age(value):
    try:
        stamp = float(value)
        if stamp > 10_000_000_000:
            stamp /= 1000
    except (TypeError, ValueError):
        if not isinstance(value, str):
            return None
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return round(time.time() - stamp, 1)


def main():
    # Three independent public snapshots: repeatability is a diagnostic only,
    # not proof of freshness when the exchange supplies no book timestamp.
    wallex_samples = []
    wallex_http_headers = []
    # Six independent GET snapshots over ~50 seconds. A changing book is
    # evidence of live updates; unchanged books are inconclusive without a
    # server-side sequence/timestamp. HTTP cache headers are logged separately.
    for sample_index in range(6):
        payload, response_headers = get_json_with_headers(WALLEX + "/v2/depth/all")
        wallex_http_headers.append(response_headers)
        if payload.get("success") is not True or not isinstance(payload.get("result"), dict):
            raise RuntimeError("Wallex bulk depth response invalid")
        books = {str(k).upper().replace("-", "").replace("_", ""): v
                 for k, v in payload["result"].items() if isinstance(v, dict)}
        stats_payload = get_json(WALLEX + "/v1/markets")
        stats_symbols = (stats_payload.get("result") or {}).get("symbols") or {}
        sample_rows = {}
        for symbol in SYMBOLS:
            book = books.get(symbol) or {}
            stats = ((stats_symbols.get(symbol) or {}).get("stats") or {})
            canonical = json.dumps(book, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            sample_rows[symbol] = {
                "book_keys": sorted(book.keys()),
                "book_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
                "bid": book.get("bid"), "ask": book.get("ask"),
                "stats_bid": stats.get("bidPrice"), "stats_ask": stats.get("askPrice"),
            }
        wallex_samples.append({"sample": sample_index + 1,
                               "checked_at_utc": datetime.now(timezone.utc).isoformat(),
                               "symbols": sample_rows})
        if sample_index < 5:
            time.sleep(10)
    w_payload = get_json(WALLEX + "/v2/depth/all")
    if w_payload.get("success") is not True or not isinstance(w_payload.get("result"), dict):
        raise RuntimeError("Wallex bulk depth response invalid")
    w_books = {str(k).upper().replace("-", "").replace("_", ""): v
               for k, v in w_payload["result"].items() if isinstance(v, dict)}
    for symbol in SYMBOLS:
        hashes = [x["symbols"][symbol]["book_sha256"] for x in wallex_samples]
        print("WALLEX_REPEATABILITY " + json.dumps({
            "symbol": symbol, "samples": len(hashes),
            "identical_book_snapshots": len(set(hashes)) == 1,
            "unique_book_snapshots": len(set(hashes)),
            "observations": [x["symbols"][symbol] for x in wallex_samples],
            "http_response_headers": wallex_http_headers,
            "note": "Changed snapshots support activity but do not prove exact freshness; unchanged snapshots are inconclusive. HTTP Date is response time, not book time."
        }, ensure_ascii=False))


    # Compare the documented single-market endpoint with bulk depth. Report
    # only structure/metadata keys and top-of-book values, never credentials.
    for symbol in SYMBOLS:
        try:
            single = get_json(WALLEX + "/v1/depth?symbol=" + symbol)
            def key_paths(value, prefix=""):
                found = []
                if isinstance(value, dict):
                    for key, child in value.items():
                        path = f"{prefix}.{key}" if prefix else str(key)
                        found.append(path)
                        if isinstance(child, (dict, list)):
                            found.extend(key_paths(child, path))
                elif isinstance(value, list) and value and isinstance(value[0], dict):
                    found.extend(key_paths(value[0], prefix + "[]"))
                return found
            paths = key_paths(single)
            time_keys = [p for p in paths if any(t in p.lower() for t in
                         ("time", "timestamp", "update", "sequence", "nonce", "version"))]
            # Wallex's single endpoint may wrap the book in result; identify
            # the first object containing bid/ask arrays.
            candidates = [single]
            if isinstance(single, dict):
                candidates.extend(v for v in single.values() if isinstance(v, dict))
            book = next((v for v in candidates if isinstance(v, dict)
                         and ("bid" in v or "bids" in v)
                         and ("ask" in v or "asks" in v)), {})
            def first_level(side):
                levels = book.get(side) or book.get(side + "s") or []
                return levels[0] if isinstance(levels, list) and levels else None
            print("WALLEX_SINGLE_DEPTH " + json.dumps({
                "symbol": symbol, "response_keys": sorted(single.keys()) if isinstance(single, dict) else [],
                "book_keys": sorted(book.keys()), "timestamp_or_sequence_paths": time_keys,
                "best_bid": first_level("bid"), "best_ask": first_level("ask"),
                "note": "No timestamp/sequence field means freshness cannot be proven from this response."
            }, ensure_ascii=False))
        except Exception as exc:
            print("WALLEX_SINGLE_DEPTH_ERROR " + json.dumps({
                "symbol": symbol, "error_type": type(exc).__name__,
                "error": str(exc)[:180]
            }, ensure_ascii=False))

    n_payload = get_json(NOBITEX + "/v3/orderbook/all")
    if n_payload.get("status") != "ok":
        raise RuntimeError("Nobitex bulk depth response invalid")
    n_books = {}
    for key, book in n_payload.items():
        if key in ("status", "lastUpdate", "lastTradePrice") or not isinstance(book, dict):
            continue
        sym = str(key).upper().replace("-", "").replace("_", "")
        if sym.endswith("IRT"):
            sym = sym[:-3] + "TMN"
        if isinstance(book.get("bids"), list) and isinstance(book.get("asks"), list):
            normalized = dict(book)
            if normalized.get("lastUpdate") is None:
                normalized["lastUpdate"] = n_payload.get("lastUpdate")
            n_books[sym] = normalized

    markets = get_json(WALLEX + "/v1/markets")
    w_markets = (markets.get("result") or {}).get("symbols") or {}

    # Diagnose markets rejected by the production bulk-book vs /v1/markets
    # guard. For discrepant symbols only, compare the single-market REST book.
    # This is diagnostic-only and does not change scanner acceptance rules.
    mismatch_count = 0
    single_checks = 0
    for raw_symbol, bulk_book in w_books.items():
        symbol = raw_symbol.upper().replace("-", "").replace("_", "")
        stats = ((w_markets.get(symbol) or {}).get("stats") or {})
        bulk_bid, bulk_ask = top(bulk_book)
        try:
            stats_bid = float(stats.get("bidPrice") or 0)
            stats_ask = float(stats.get("askPrice") or 0)
        except (TypeError, ValueError):
            continue
        if not (bulk_bid > 0 and bulk_ask > 0 and stats_bid > 0 and stats_ask > 0):
            continue
        bid_gap = abs(bulk_bid - stats_bid) / stats_bid * 100
        ask_gap = abs(bulk_ask - stats_ask) / stats_ask * 100
        if max(bid_gap, ask_gap) <= 20:
            continue
        mismatch_count += 1
        try:
            single_payload = get_json(WALLEX + "/v1/depth?symbol=" + symbol)
            single_result = single_payload.get("result") if isinstance(single_payload, dict) else None
            single_book = single_result if isinstance(single_result, dict) else {}
            single_bid, single_ask = top(single_book)
            single_bid_gap = (abs(single_bid - stats_bid) / stats_bid * 100) if single_bid > 0 else None
            single_ask_gap = (abs(single_ask - stats_ask) / stats_ask * 100) if single_ask > 0 else None
            single_checks += 1
            print("WALLEX_BULK_SINGLE_GUARD_DIAGNOSTIC " + json.dumps({
                "symbol": symbol,
                "bulk_bid": bulk_bid, "bulk_ask": bulk_ask,
                "stats_bid": stats_bid, "stats_ask": stats_ask,
                "bulk_bid_gap_pct": round(bid_gap, 4),
                "bulk_ask_gap_pct": round(ask_gap, 4),
                "single_bid": single_bid, "single_ask": single_ask,
                "single_bid_gap_pct": None if single_bid_gap is None else round(single_bid_gap, 4),
                "single_ask_gap_pct": None if single_ask_gap is None else round(single_ask_gap, 4),
                "single_book_valid": bool(single_bid > 0 and single_ask > single_bid),
                "interpretation": "single_matches_stats" if single_bid_gap is not None and single_ask_gap is not None and max(single_bid_gap, single_ask_gap) <= 20 else "inconclusive_or_both_diverge"
            }, ensure_ascii=False))
            time.sleep(0.12)
        except Exception as exc:
            print("WALLEX_BULK_SINGLE_GUARD_ERROR " + json.dumps({
                "symbol": symbol, "error_type": type(exc).__name__,
                "error": str(exc)[:160]
            }, ensure_ascii=False))
    print("WALLEX_BULK_SINGLE_GUARD_SUMMARY " + json.dumps({
        "bulk_markets": len(w_books), "markets_over_20pct_gap": mismatch_count,
        "single_endpoint_checks": single_checks
    }))

    results = []
    for symbol in SYMBOLS:
        row = {"symbol": symbol, "quote_unit": "Toman"}
        w_book = w_books.get(symbol) or {}
        n_book = n_books.get(symbol) or {}
        w_bid, w_ask = top(w_book)
        n_bid, n_ask = top(n_book, rial_to_toman=True)
        row["wallex"] = {"book_found": bool(w_book), "bid": w_bid, "ask": w_ask,
                         "book_valid": bool(w_bid > 0 and w_ask > w_bid),
                         "keys": sorted(w_book.keys())[:20]}
        row["nobitex"] = {"book_found": bool(n_book), "bid_toman": n_bid, "ask_toman": n_ask,
                          "book_valid": bool(n_bid > 0 and n_ask > n_bid),
                          "lastUpdate": n_book.get("lastUpdate"),
                          "book_age_seconds": stamp_age(n_book.get("lastUpdate"))}
        stats = ((w_markets.get(symbol) or {}).get("stats") or {})
        row["wallex_market_stats"] = {"bid": stats.get("bidPrice"),
                                      "ask": stats.get("askPrice"),
                                      "last": stats.get("lastPrice")}
        try:
            trades = get_json(WALLEX + "/v1/trades?symbol=" + symbol)
            trade_rows = ((trades.get("result") or {}).get("latestTrades") or [])
            ages = [stamp_age(x.get("timestamp")) for x in trade_rows
                    if isinstance(x, dict) and x.get("timestamp")]
            ages = [x for x in ages if x is not None]
            row["wallex_latest_trade_age_seconds"] = min(ages) if ages else None
        except Exception as exc:
            row["wallex_trade_error"] = type(exc).__name__ + ": " + str(exc)[:160]

        if row["wallex"]["book_valid"] and row["nobitex"]["book_valid"]:
            row["raw_top_spread_pct"] = {
                "buy_wallex_sell_nobitex": round((n_bid / w_ask - 1) * 100, 4),
                "buy_nobitex_sell_wallex": round((w_bid / n_ask - 1) * 100, 4)}
            row["paper_depth_simulation_350000_toman"] = {
                "buy_wallex_sell_nobitex": simulate_direction(w_book, n_book, rial_sell=True),
                "buy_nobitex_sell_wallex": simulate_direction(n_book, w_book, rial_buy=True)}
        results.append(row)

    print(json.dumps({"mode": "PUBLIC_READ_ONLY_BULK_ENDPOINTS",
                      "wallex_book_count": len(w_books), "nobitex_book_count": len(n_books),
                      "checked_at_utc": datetime.now(timezone.utc).isoformat(),
                      "results": results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
