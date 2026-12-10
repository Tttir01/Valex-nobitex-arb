#!/usr/bin/env python3
"""Read-only diagnostic: compare Wallex WS depth channels with REST envelope."""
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
        "User-Agent": "wallex-readonly-parity-probe/1.2",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    })
    with urllib.request.urlopen(req, timeout=12) as response:
        return json.loads(response.read().decode("utf-8"))


def is_row(value):
    if isinstance(value, dict):
        return "price" in value and ("quantity" in value or "amount" in value)
    return (isinstance(value, list) and len(value) >= 2
            and all(isinstance(v, (int, float, str)) for v in value[:2]))


def find_level_arrays(obj, path="$", depth=0):
    found = []
    if depth > 10:
        return found
    if isinstance(obj, list):
        if obj and all(is_row(x) for x in obj):
            found.append((path, obj))
        else:
            for i, value in enumerate(obj[:30]):
                found.extend(find_level_arrays(value, f"{path}[{i}]", depth + 1))
    elif isinstance(obj, dict):
        for key, value in obj.items():
            found.extend(find_level_arrays(value, f"{path}.{key}", depth + 1))
    return found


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
    candidates = find_level_arrays(obj)
    return candidates[0][1] if candidates else None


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


def schema_summary(payload):
    candidates = find_level_arrays(payload)
    return {
        "top_keys": list(payload.keys()) if isinstance(payload, dict) else type(payload).__name__,
        "level_array_paths": [
            {"path": path, "count": len(rows),
             "first3": rows[:3]}
            for path, rows in candidates[:20]
        ],
    }


def main():
    ws_books = {}
    ws_counts = defaultdict(int)
    ws_hashes = defaultdict(set)
    ws_paths = {}
    errors = []
    rest_checks = []
    start = time.monotonic()
    last_rest = 0.0
    sockets = {}
    schema_printed = False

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
                    obj = json.loads(raw)
                    candidates = find_level_arrays(obj)
                    if candidates:
                        path, rows = candidates[0]
                        levels = normalize(rows, reverse=(side == "buyDepth"))
                        if levels:
                            ws_books[side] = levels
                            ws_paths[side] = path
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
                    candidates = find_level_arrays(payload)
                    if not schema_printed:
                        print("REST_SCHEMA " + json.dumps(schema_summary(payload), separators=(",", ":")))
                        schema_printed = True
                    # Keep candidate paths explicit in each sample to reveal envelope ambiguity.
                    by_path = {path: normalize(rows, reverse=("bid" in path.lower() or "buy" in path.lower()))
                               for path, rows in candidates}
                    bid_candidates = [(p, v) for p, v in by_path.items()
                                      if any(k in p.lower() for k in ("bid", "buy"))]
                    ask_candidates = [(p, v) for p, v in by_path.items()
                                      if any(k in p.lower() for k in ("ask", "sell"))]
                    bid_path, bid = bid_candidates[0] if bid_candidates else ("", [])
                    ask_path, ask = ask_candidates[0] if ask_candidates else ("", [])
                    check = {
                        "elapsed_s": round(now - start, 2),
                        "rest_bid_path": bid_path,
                        "rest_ask_path": ask_path,
                        "ws_buy_path": ws_paths.get("buyDepth", ""),
                        "ws_sell_path": ws_paths.get("sellDepth", ""),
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
            "ws_payload_paths": ws_paths,
            "rest_samples": len(rest_checks),
            "ws_rest_comparable_samples": {
                side: sum(1 for c in rest_checks if c[side].get("comparable"))
                for side in SIDES
            },
            "errors": errors[:20],
            "note": "Receive-time comparison only; no exchange timestamp/sequence. No trading actions."
        }, separators=(",", ":")))
    finally:
        for ws in sockets.values():
            try:
                ws.close()
            except Exception:
                pass


if __name__ == "__main__":
    main()
