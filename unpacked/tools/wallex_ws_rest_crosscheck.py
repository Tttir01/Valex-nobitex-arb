"""Read-only comparison of Wallex raw WS depth and official REST single-symbol depth."""
import json
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.request import Request, urlopen
from urllib.error import URLError

from websocket import WebSocketTimeoutException, create_connection

WS_URL = "wss://api.wallex.ir/ws"
REST_URL = "https://api.wallex.ir/v1/depth?symbol="
SYMBOLS = ("BTCTMN", "ETHTMN", "BTCUSDT", "XPLTMN")
WINDOW_SECONDS = 300
REST_INTERVAL_SECONDS = 30
WS_TIMEOUT_SECONDS = 3


def rest_json(url):
    req = Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "WallexReadOnlyWSRESTCrosscheck/1.0",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    })
    with urlopen(req, timeout=12) as response:
        return json.loads(response.read())


def price_qty(row):
    try:
        if isinstance(row, dict):
            return float(row.get("price") or row.get("rate") or 0), float(
                row.get("quantity") or row.get("amount") or row.get("volume") or row.get("qty") or 0
            )
        return float(row[0]), float(row[1])
    except (TypeError, ValueError, IndexError):
        return 0.0, 0.0


def top_ws(data, side):
    if not isinstance(data, list):
        return None, 0
    values = [price_qty(x)[0] for x in data if price_qty(x)[0] > 0]
    if not values:
        return None, len(data)
    return (max(values) if side == "buyDepth" else min(values)), len(data)


def rest_book(payload):
    candidates = [payload]
    if isinstance(payload, dict):
        for key in ("result", "data"):
            if isinstance(payload.get(key), dict):
                candidates.append(payload[key])
    for item in candidates:
        if not isinstance(item, dict):
            continue
        has_bid = any(k in item for k in ("bid", "bids"))
        has_ask = any(k in item for k in ("ask", "asks"))
        if has_bid or has_ask:
            return item
    return {}


def top_rest(book, side):
    key_options = ("bid", "bids") if side == "buyDepth" else ("ask", "asks")
    rows = next((book.get(k) for k in key_options if isinstance(book.get(k), list)), None)
    if rows is None:
        row = next((book.get(k) for k in key_options if isinstance(book.get(k), dict)), None)
        rows = [row] if row else []
    values = [price_qty(x)[0] for x in rows if price_qty(x)[0] > 0]
    if not values:
        return None, len(rows)
    return (max(values) if side == "buyDepth" else min(values)), len(rows)


def pct_gap(a, b):
    if a is None or b is None or b == 0:
        return None
    return round(abs(a - b) / abs(b) * 100, 6)


def probe(symbol):
    latest = {"buyDepth": None, "sellDepth": None}
    latest_at = {"buyDepth": None, "sellDepth": None}
    message_counts = {"buyDepth": 0, "sellDepth": 0}
    rest_checks = []
    errors = []
    started = time.monotonic()
    deadline = started + WINDOW_SECONDS
    next_rest = started + REST_INTERVAL_SECONDS
    ws = None
    try:
        ws = create_connection(WS_URL, timeout=15)
        ws.settimeout(WS_TIMEOUT_SECONDS)
        for side in latest:
            ws.send(json.dumps(["subscribe", {"channel": f"{symbol}@{side}"}], separators=(",", ":")))
        print(f"CROSSCHECK_CONNECTED symbol={symbol}", flush=True)

        while time.monotonic() < deadline:
            now = time.monotonic()
            if now >= next_rest:
                snapshot = {"elapsed_s": round(now - started, 1), "symbol": symbol}
                try:
                    payload = rest_json(REST_URL + symbol)
                    book = rest_book(payload)
                    for side in ("buyDepth", "sellDepth"):
                        ws_price, ws_rows = top_ws(latest[side], side) if latest[side] is not None else (None, 0)
                        rest_price, rest_rows = top_rest(book, side)
                        received_age = round(now - latest_at[side], 2) if latest_at[side] is not None else None
                        snapshot[side] = {
                            "ws_best_price": ws_price,
                            "rest_best_price": rest_price,
                            "gap_pct": pct_gap(ws_price, rest_price),
                            "ws_levels": ws_rows,
                            "rest_levels": rest_rows,
                            "ws_last_message_age_s": received_age,
                        }
                    rest_checks.append(snapshot)
                    print("CROSSCHECK_SAMPLE " + json.dumps(snapshot, separators=(",", ":")), flush=True)
                except Exception as exc:
                    errors.append(type(exc).__name__)
                    print(f"CROSSCHECK_REST_ERROR symbol={symbol} type={type(exc).__name__}", flush=True)
                next_rest += REST_INTERVAL_SECONDS

            try:
                raw = ws.recv()
            except WebSocketTimeoutException:
                continue
            payload = json.loads(raw)
            if not isinstance(payload, list) or len(payload) < 2:
                continue
            channel, data = payload[0], payload[1]
            for side in latest:
                if channel == f"{symbol}@{side}" and isinstance(data, list):
                    latest[side] = data
                    latest_at[side] = time.monotonic()
                    message_counts[side] += 1

    except Exception as exc:
        errors.append(type(exc).__name__)
        print(f"CROSSCHECK_WS_ERROR symbol={symbol} type={type(exc).__name__}", flush=True)
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    gaps = [sample[side]["gap_pct"] for sample in rest_checks
            for side in ("buyDepth", "sellDepth") if sample.get(side, {}).get("gap_pct") is not None]
    summary = {
        "symbol": symbol,
        "ws_messages": message_counts,
        "rest_samples": len(rest_checks),
        "valid_price_comparisons": len(gaps),
        "median_top_price_gap_pct": round(statistics.median(gaps), 6) if gaps else None,
        "max_top_price_gap_pct": round(max(gaps), 6) if gaps else None,
        "samples": rest_checks,
        "errors": errors,
        "elapsed_s": round(time.monotonic() - started, 1),
        "interpretation": "comparison_only; REST response time is not an exchange book timestamp",
    }
    print("CROSSCHECK_SUMMARY " + json.dumps(summary, separators=(",", ":")), flush=True)
    return errors


def main():
    print(f"CROSSCHECK_START symbols={','.join(SYMBOLS)} duration={WINDOW_SECONDS}s REST_interval={REST_INTERVAL_SECONDS}s", flush=True)
    with ThreadPoolExecutor(max_workers=len(SYMBOLS)) as pool:
        futures = [pool.submit(probe, symbol) for symbol in SYMBOLS]
        results = [future.result() for future in as_completed(futures)]
    failures = sum(len(x) for x in results)
    print(f"CROSSCHECK_DONE symbols={len(results)} errors={failures}", flush=True)
    if failures:
        raise SystemExit("Read-only cross-check had one or more errors")


if __name__ == "__main__":
    main()
