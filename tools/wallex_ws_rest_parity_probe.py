#!/usr/bin/env python3
"""Read-only parity probe: Wallex raw WS depth versus REST depth."""
import hashlib
import json
import time
import urllib.parse
import urllib.request
from collections import defaultdict

import websocket

WS_URL = "wss://api.wallex.ir/ws"
REST_URL = "https://api.wallex.ir/v1/depth"
SYMBOL = "BTCTMN"
WINDOW_SECONDS = 180
REST_INTERVAL_SECONDS = 10
SIDES = ("buyDepth", "sellDepth")


def get_json(url):
    req = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "wallex-readonly-parity-probe/1.1",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    })
    with urllib.request.urlopen(req, timeout=12) as response:
        return json.loads(response.read().decode("utf-8"))


def is_level_array(value):
    return (isinstance(value, list) and len(value) >= 2
            and isinstance(value[0], (int, float, str))
            and isinstance(value[1], (int, float, str)))


def find_levels(obj, depth=0):
    """Find dict rows or [price, quantity, ...] rows in nested payloads."""
    if depth > 10:
        return None
    if isinstance(obj, list):
        if obj and all(
            (isinstance(x, dict) and "price" in x and
             ("quantity" in x or "amount" in x)) or is_level_array(x)
            for x in obj
        ):
            return obj
        for item in obj:
            found = find_levels(item, depth + 1)
            if found is not None:
                return found
    elif isinstance(obj, dict):
        for key in ("bid", "bids", "ask", "asks", "buy", "sell",
                    "buyDepth", "sellDepth", "result", "data"):
            if key in obj:
                found = find_levels(obj[key], depth + 1)
                if found is not None:
                    return found
        for value in obj.values():
            found = find_levels(value, depth + 1)
            if found is not None:
                return found
    return None


def normalize(rows, reverse):
    out = []
    for row in (rows or []):
        try:
            if isinstance(row, dict):
                price = float(row["price"])
                qty = float(row.get("quantity", row.get("amount")))
            else:
                price, qty = float(row[0]), float(row[1])
            if price > 0 and qty >= 0:
                out.append((price, qty))
        except (TypeError, ValueError, KeyError, IndexError):
            continue
    return sorted(out, key=lambda x: x[0], reverse=reverse)


def extract_ws_levels(message):
    obj = json.loads(message)
    return find_levels(obj)


def rest_side(payload, keys, reverse):
    if isinstance(payload, dict):
        for key in keys:
            if key in payload:
                rows = find_levels(payload[key])
                if rows is not None:
                    return normalize(rows, reverse)
    return normalize(find_levels(payload), reverse)


def compact(levels):
    return [{"price": p, "quantity": q} for p, q in levels[:5]]


def compare(ws_levels, rest_levels):
    if not ws_levels or not rest_levels:
        return {"comparable": False, "reason": "missing_side"}
    w, r = ws_levels[0], rest_levels[0]
    return {
        "comparable": True,
        "ws_best_price": w[0],
        "rest_best_price": r[0],
        "best_price_gap_pct": round(abs(w[0] - r[0]) / r[0] * 100, 6),
        "ws_best_qty": w[1],
        "rest_best_qty": r[1],
        "best_qty_gap_pct": round(abs(w[1] - r[1]) / r[1] * 100, 6) if r[1] else None,
        "ws_top5": compact(ws_levels),
        "rest_top5": compact(rest_levels),
    }


def main():
    ws_books = {}
    ws_counts = defaultdict(int)
    ws_hashes = defaultdict(set)
    errors = []
    rest_checks = []
    start = time.monotonic()
    last_rest = 0.0
    sockets = {}

    try:
        for side in SIDES:
            ws = websocket.create_connection(
                WS_URL, timeout=8, origin="https://wallex.ir"
            )
            ws.send(json.dumps(["subscribe", {"channel": f"{SYMBOL}@{side}"}]))
            sockets[side] = ws
        print(f"PARITY_START symbol={SYMBOL} window={WINDOW_SECONDS}s rest_interval={REST_INTERVAL_SECONDS}s")

        while time.monotonic() - start < WINDOW_SECONDS:
            for side, ws in sockets.items():
                ws.settimeout(0.35)
                try:
                    raw = ws.recv()
                    if not raw:
                        continue
                    rows = extract_ws_levels(raw)
                    if rows is not None:
                        levels = normalize(rows, reverse=(side == "buyDepth"))
                        if levels:
                            ws_books[side] = levels
                            ws_counts[side] += 1
                            digest = hashlib.sha256(
                                json.dumps(levels, separators=(",", ":")).encode()
                            ).hexdigest()
                            ws_hashes[side].add(digest)
                except websocket.WebSocketTimeoutException:
                    pass
                except Exception as exc:
                    errors.append(f"{side}:{type(exc).__name__}")

            now = time.monotonic()
            if now - last_rest >= REST_INTERVAL_SECONDS:
                last_rest = now
                try:
                    url = REST_URL + "?" + urllib.parse.urlencode({"symbol": SYMBOL})
                    payload = get_json(url)
                    bid = rest_side(payload, ("bid", "bids", "buy", "buyDepth"), True)
                    ask = rest_side(payload, ("ask", "asks", "sell", "sellDepth"), False)
                    check = {
                        "elapsed_s": round(now - start, 2),
                        "buyDepth": compare(ws_books.get("buyDepth"), bid),
                        "sellDepth": compare(ws_books.get("sellDepth"), ask),
                    }
                    rest_checks.append(check)
                    print("PARITY_SAMPLE " + json.dumps(check, separators=(",", ":")))
                except Exception as exc:
                    errors.append(f"REST:{type(exc).__name__}:{str(exc)[:120]}")
                    print(f"PARITY_REST_ERROR type={type(exc).__name__}")

        print("PARITY_SUMMARY " + json.dumps({
            "symbol": SYMBOL,
            "elapsed_s": round(time.monotonic() - start, 2),
            "ws_messages": dict(ws_counts),
            "ws_unique_books": {k: len(v) for k, v in ws_hashes.items()},
            "rest_samples": len(rest_checks),
            "ws_rest_comparable_samples": {
                side: sum(1 for c in rest_checks if c[side].get("comparable"))
                for side in SIDES
            },
            "errors": errors[:20],
            "note": "WS payloads have no exchange timestamp/sequence; comparisons are receive-time snapshots, not atomic exchange snapshots."
        }, separators=(",", ":")))
    finally:
        for ws in sockets.values():
            try:
                ws.close()
            except Exception:
                pass


if __name__ == "__main__":
    main()
