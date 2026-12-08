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


def levels(book, side, rial_to_toman=False):
    raw = book.get(side) or []
    if isinstance(raw, dict):
        raw = [raw]
    out = []
    for item in raw if isinstance(raw, list) else []:
        try:
            if isinstance(item, dict):
                price = float(item.get("price", item.get("rate", 0)) or 0)
                qty = float(item.get("quantity", item.get("amount", item.get("volume", item.get("qty", 0)))) or 0)
            else:
                price, qty = float(item[0]), float(item[1])
            if rial_to_toman:
                price /= 10.0
            if price > 0 and qty > 0:
                out.append((price, qty))
        except (TypeError, ValueError, IndexError):
            continue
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
    budget = 350000.0
    buy = buy_quote(levels(buy_book, "asks", rial_buy), budget)
    if not buy["filled"]:
        return {"fully_executable": False, "buy": buy}
    sell = sell_base(levels(sell_book, "bids", rial_sell), buy["base_qty"])
    if not sell["filled"]:
        return {"fully_executable": False, "buy": buy, "sell": sell}
    spent, proceeds = buy["spent_toman"], sell["proceeds_toman"]
    net = proceeds - spent - spent*0.0025 - proceeds*0.0025 - (spent+proceeds)*0.002 - spent*0.003
    return {"fully_executable": True, "spent_toman": round(spent, 2),
            "base_qty": round(buy["base_qty"], 8), "proceeds_toman": round(proceeds, 2),
            "gross_profit_toman": round(proceeds-spent, 2),
            "estimated_net_profit_toman": round(net, 2),
            "estimated_net_profit_pct": round(net/spent*100, 4),
            "assumptions": "0.25% fee per side, 0.20% slippage per side, 0.30% transfer cost"}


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
            n_bid_raw, n_ask_raw = top(n_book, rial_to_toman=True)
            n_bid, n_ask = n_bid_raw, n_ask_raw
            row["nobitex"] = {
                "success": n_payload.get("status") == "ok",
                "bid_toman": n_bid, "ask_toman": n_ask,
                "bid_raw_rial": n_bid_raw * 10.0, "ask_raw_rial": n_ask_raw * 10.0,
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
            row["paper_depth_simulation_350000_toman"] = {
                "buy_wallex_sell_nobitex": simulate_direction(w_book, n_book),
                "buy_nobitex_sell_wallex": simulate_direction(n_book, w_book, rial_buy=True),
            }
        results.append(row)
    print(json.dumps({"mode": "PUBLIC_READ_ONLY", "checked_at_utc":
                      datetime.now(timezone.utc).isoformat(), "results": results},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
