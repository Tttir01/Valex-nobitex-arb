"""Read-only fresh single-market depth diagnostic for XPLTMN and ZILTMN."""
from __future__ import annotations
import json
import time
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.error import URLError
from urllib.parse import urlencode

WALLEX = "https://api.wallex.ir"
NOBITEX = "https://apiv2.nobitex.ir"
SYMBOLS = ("XPLTMN", "ZILTMN")
TIMEOUT = 12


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


def unwrap(payload):
    cur = payload
    for _ in range(4):
        if isinstance(cur, dict) and any(k in cur for k in ("bids", "asks", "bid", "ask")):
            return cur
        if isinstance(cur, dict):
            nxt = cur.get("result", cur.get("data"))
            if isinstance(nxt, dict):
                cur = nxt
                continue
        break
    return cur if isinstance(cur, dict) else {}


def px(level):
    try:
        if isinstance(level, dict):
            return float(level.get("price", level.get("rate", 0)) or 0)
        return float(level[0]) if isinstance(level, (list, tuple)) else float(level)
    except (TypeError, ValueError, IndexError):
        return 0.0


def top(book):
    bids = book.get("bids") or book.get("bid") or []
    asks = book.get("asks") or book.get("ask") or []
    if isinstance(bids, dict):
        bids = [bids]
    if isinstance(asks, dict):
        asks = [asks]
    bid = max((px(x) for x in bids), default=0.0)
    asks_valid = [px(x) for x in asks if px(x) > 0]
    ask = min(asks_valid, default=0.0)
    return bid, ask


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
    results = []
    for symbol in SYMBOLS:
        base = symbol[:-3]
        row = {"symbol": symbol, "quote_unit": "Toman"}
        try:
            w_payload = get_json(WALLEX + "/v1/depth?" + urlencode({"symbol": symbol}))
            w_book = unwrap(w_payload)
            w_bid, w_ask = top(w_book)
            row["wallex"] = {
                "success": w_payload.get("success") is True,
                "bid": w_bid, "ask": w_ask,
                "book_valid": bool(w_bid > 0 and w_ask > w_bid),
                "book_timestamp": w_book.get("lastUpdate"),
            }
        except Exception as exc:
            row["wallex_error"] = type(exc).__name__ + ": " + str(exc)[:180]

        try:
            n_payload = get_json(NOBITEX + "/v3/orderbook/" + base + "IRT")
            n_book = unwrap(n_payload)
            n_bid_raw, n_ask_raw = top(n_book)
            n_bid, n_ask = n_bid_raw / 10.0, n_ask_raw / 10.0
            row["nobitex"] = {
                "success": n_payload.get("status") == "ok",
                "bid_toman": n_bid, "ask_toman": n_ask,
                "bid_raw_rial": n_bid_raw, "ask_raw_rial": n_ask_raw,
                "book_valid": bool(n_bid > 0 and n_ask > n_bid),
                "lastUpdate": n_book.get("lastUpdate"),
                "book_age_seconds": stamp_age(n_book.get("lastUpdate")),
            }
        except Exception as exc:
            row["nobitex_error"] = type(exc).__name__ + ": " + str(exc)[:180]

        try:
            trades = get_json(WALLEX + "/v1/trades?" + urlencode({"symbol": symbol}))
            trade_rows = ((trades.get("result") or {}).get("latestTrades") or [])
            trade_stamps = [x.get("timestamp") for x in trade_rows
                            if isinstance(x, dict) and x.get("timestamp")]
            ages = [stamp_age(x) for x in trade_stamps]
            ages = [x for x in ages if x is not None]
            row["wallex_latest_trade_age_seconds"] = min(ages) if ages else None
        except Exception as exc:
            row["wallex_trade_error"] = type(exc).__name__ + ": " + str(exc)[:160]

        try:
            markets = get_json(WALLEX + "/v1/markets")
            symbols_map = (markets.get("result") or {}).get("symbols") or {}
            market = symbols_map.get(symbol) if isinstance(symbols_map, dict) else None
            stats = (market or {}).get("stats") or {}
            row["wallex_market_stats"] = {
                "bid": stats.get("bidPrice"), "ask": stats.get("askPrice"),
                "last": stats.get("lastPrice"),
            }
        except Exception as exc:
            row["wallex_stats_error"] = type(exc).__name__ + ": " + str(exc)[:160]

        w = row.get("wallex") or {}
        n = row.get("nobitex") or {}
        if w.get("book_valid") and n.get("book_valid"):
            w_to_n = (n["bid_toman"] / w["ask"] - 1) * 100
            n_to_w = (w["bid"] / n["ask_toman"] - 1) * 100
            row["raw_top_spread_pct"] = {
                "buy_wallex_sell_nobitex": round(w_to_n, 4),
                "buy_nobitex_sell_wallex": round(n_to_w, 4),
                "note": "Gross top-of-book spread only; excludes fees, slippage, transfer and depth."
            }
        results.append(row)
    print(json.dumps({"mode": "PUBLIC_READ_ONLY", "checked_at_utc":
                      datetime.now(timezone.utc).isoformat(), "results": results},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
