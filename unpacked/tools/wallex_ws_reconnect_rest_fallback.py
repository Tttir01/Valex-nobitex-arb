"""Read-only WS reconnect and REST fallback diagnostic for Wallex."""
import json
import statistics
import time
from urllib.request import Request, urlopen
from websocket import WebSocketTimeoutException, create_connection

WS_URL = "wss://api.wallex.ir/ws"
REST_URL = "https://api.wallex.ir/v1/depth?symbol="
SYMBOLS = ("BTCTMN", "ETHTMN", "BTCUSDT")
WINDOW_SECONDS = 300
REST_INTERVAL_SECONDS = 10
WS_TIMEOUT_SECONDS = 2
MAX_WS_AGE_SECONDS = 10
FORCED_DISCONNECT_AT = 60
FORCED_OUTAGE_SECONDS = 22


def price_qty(row):
    try:
        if isinstance(row, dict):
            return float(row.get("price") or row.get("rate") or 0)
        return float(row[0])
    except (TypeError, ValueError, IndexError):
        return 0.0


def best_ws(rows, side):
    if not isinstance(rows, list):
        return None
    values = [price_qty(row) for row in rows]
    values = [value for value in values if value > 0]
    if not values:
        return None
    return max(values) if side == "buyDepth" else min(values)


def rest_book(payload):
    candidates = [payload]
    if isinstance(payload, dict):
        for key in ("result", "data"):
            if isinstance(payload.get(key), dict):
                candidates.append(payload[key])
    for item in candidates:
        if isinstance(item, dict) and any(k in item for k in ("bid", "bids", "ask", "asks")):
            return item
    return {}


def best_rest(book, side):
    keys = ("bid", "bids") if side == "buyDepth" else ("ask", "asks")
    rows = next((book.get(key) for key in keys if isinstance(book.get(key), list)), [])
    if not rows:
        row = next((book.get(key) for key in keys if isinstance(book.get(key), dict)), None)
        rows = [row] if row else []
    values = [price_qty(row) for row in rows]
    values = [value for value in values if value > 0]
    if not values:
        return None
    return max(values) if side == "buyDepth" else min(values)


def rest_snapshot(symbol):
    request = Request(
        REST_URL + symbol,
        headers={"Accept": "application/json", "User-Agent": "WallexReadOnlyFailover/1.0",
                 "Cache-Control": "no-cache", "Pragma": "no-cache"},
    )
    with urlopen(request, timeout=12) as response:
        book = rest_book(json.loads(response.read()))
    return {side: best_rest(book, side) for side in ("buyDepth", "sellDepth")}


def connect(symbol):
    ws = create_connection(WS_URL, timeout=12)
    ws.settimeout(WS_TIMEOUT_SECONDS)
    for side in ("buyDepth", "sellDepth"):
        ws.send(json.dumps(["subscribe", {"channel": f"{symbol}@{side}"}], separators=(",", ":")))
    return ws


def probe(symbol):
    started = time.monotonic()
    deadline = started + WINDOW_SECONDS
    next_rest = started
    latest = {"buyDepth": None, "sellDepth": None}
    latest_at = {"buyDepth": None, "sellDepth": None}
    counts = {"buyDepth": 0, "sellDepth": 0}
    errors = []
    reconnects = 0
    forced = False
    forced_reconnect_at = None
    fallback_samples = 0
    fallback_during_forced_outage = 0
    ws_samples = 0
    gaps = []
    ws = None

    while time.monotonic() < deadline:
        now = time.monotonic()
        elapsed = now - started

        if not forced and elapsed >= FORCED_DISCONNECT_AT:
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass
            ws = None
            forced = True
            forced_reconnect_at = time.monotonic() + FORCED_OUTAGE_SECONDS
            print(f"FORCED_DISCONNECT symbol={symbol} elapsed={elapsed:.1f}s outage_s={FORCED_OUTAGE_SECONDS}", flush=True)

        if ws is None and (forced_reconnect_at is None or time.monotonic() >= forced_reconnect_at):
            try:
                ws = connect(symbol)
                reconnects += 1
                print(f"WS_CONNECTED symbol={symbol} reconnect_count={reconnects}", flush=True)
            except Exception as exc:
                errors.append(type(exc).__name__)
                print(f"WS_CONNECT_ERROR symbol={symbol} type={type(exc).__name__}", flush=True)
                time.sleep(2)

        if now >= next_rest:
            try:
                rest = rest_snapshot(symbol)
                chosen = {}
                modes = {}
                for side in ("buyDepth", "sellDepth"):
                    age = now - latest_at[side] if latest_at[side] is not None else None
                    fresh = age is not None and age <= MAX_WS_AGE_SECONDS
                    ws_price = best_ws(latest[side], side)
                    rest_price = rest[side]
                    if fresh and ws_price is not None:
                        chosen[side], modes[side] = ws_price, "WS"
                        ws_samples += 1
                        if rest_price:
                            gaps.append(abs(ws_price - rest_price) / abs(rest_price) * 100)
                    else:
                        chosen[side], modes[side] = rest_price, "REST_FALLBACK"
                        fallback_samples += 1
                        if forced_reconnect_at is not None and now < forced_reconnect_at:
                            fallback_during_forced_outage += 1
                print("FAILOVER_SAMPLE " + json.dumps({
                    "symbol": symbol, "elapsed_s": round(elapsed, 1),
                    "modes": modes, "selected_best_prices": chosen,
                    "ws_message_age_s": {
                        side: round(now - latest_at[side], 2) if latest_at[side] is not None else None
                        for side in latest
                    },
                }, separators=(",", ":")), flush=True)
            except Exception as exc:
                errors.append(type(exc).__name__)
                print(f"REST_ERROR symbol={symbol} type={type(exc).__name__}", flush=True)
            next_rest += REST_INTERVAL_SECONDS

        if ws is not None:
            try:
                raw = ws.recv()
                payload = json.loads(raw)
                if isinstance(payload, list) and len(payload) >= 2:
                    channel, data = payload[0], payload[1]
                    for side in latest:
                        if channel == f"{symbol}@{side}" and isinstance(data, list):
                            latest[side] = data
                            latest_at[side] = time.monotonic()
                            counts[side] += 1
            except WebSocketTimeoutException:
                pass
            except Exception as exc:
                errors.append(type(exc).__name__)
                print(f"WS_READ_ERROR symbol={symbol} type={type(exc).__name__}", flush=True)
                try:
                    ws.close()
                except Exception:
                    pass
                ws = None
        else:
            time.sleep(0.2)

    if ws is not None:
        try:
            ws.close()
        except Exception:
            pass

    summary = {
        "symbol": symbol, "duration_s": round(time.monotonic() - started, 1),
        "ws_messages": counts, "reconnects_including_initial": reconnects,
        "forced_disconnect_exercised": forced, "forced_outage_seconds": FORCED_OUTAGE_SECONDS,
        "fallback_side_samples": fallback_samples,
        "fallback_during_forced_outage_side_samples": fallback_during_forced_outage,
        "fresh_ws_side_samples": ws_samples,
        "median_ws_rest_gap_pct": round(statistics.median(gaps), 6) if gaps else None,
        "max_ws_rest_gap_pct": round(max(gaps), 6) if gaps else None,
        "errors": errors,
        "interpretation": "diagnostic_only; controlled WS blackout tests REST fallback before reconnect; no orders submitted",
    }
    print("FAILOVER_SUMMARY " + json.dumps(summary, separators=(",", ":")), flush=True)
    return errors, forced


def main():
    print(f"FAILOVER_START symbols={','.join(SYMBOLS)} duration={WINDOW_SECONDS}s freshness={MAX_WS_AGE_SECONDS}s", flush=True)
    all_errors = []
    all_forced = []
    for symbol in SYMBOLS:
        errors, forced = probe(symbol)
        all_errors.extend(errors)
        all_forced.append(forced)
    print(f"FAILOVER_DONE symbols={len(SYMBOLS)} errors={len(all_errors)} forced_disconnects={sum(all_forced)}", flush=True)
    if all_errors or not all(all_forced):
        raise SystemExit("Failover diagnostic did not pass cleanly")


if __name__ == "__main__":
    main()
