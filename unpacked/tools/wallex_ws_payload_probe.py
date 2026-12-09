"""Read-only probe of public Wallex raw WebSocket depth payload shapes. Diagnostic only."""
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from websocket import WebSocketTimeoutException, create_connection

URL = "wss://api.wallex.ir/ws"
SYMBOLS = ("BTCTMN", "XPLTMN")
SIDES = ("buyDepth", "sellDepth")
WINDOW_SECONDS = 45
MAX_SAMPLES_PER_CHANNEL = 2


def shape(value, depth=0):
    if depth >= 4:
        return {"type": type(value).__name__}
    if isinstance(value, dict):
        return {
            "type": "dict",
            "keys": sorted(str(k) for k in value.keys())[:30],
            "samples": {
                str(k): shape(v, depth + 1)
                for k, v in list(value.items())[:5]
            },
        }
    if isinstance(value, (list, tuple)):
        return {
            "type": type(value).__name__,
            "length": len(value),
            "items": [shape(v, depth + 1) for v in value[:3]],
        }
    if isinstance(value, (str, int, float, bool)) or value is None:
        text = value if not isinstance(value, str) else value[:100]
        return {"type": type(value).__name__, "sample": text}
    return {"type": type(value).__name__}


def probe(symbol):
    counts = {side: 0 for side in SIDES}
    samples = {side: [] for side in SIDES}
    errors = 0
    ws = None
    started = time.monotonic()
    try:
        ws = create_connection(URL, timeout=15)
        ws.settimeout(3)
        print(f"PAYLOAD_PROBE_CONNECTED symbol={symbol}", flush=True)
        for side in SIDES:
            ws.send(json.dumps(["subscribe", {"channel": f"{symbol}@{side}"}], separators=(",", ":")))
        deadline = started + WINDOW_SECONDS
        while time.monotonic() < deadline:
            try:
                raw = ws.recv()
            except WebSocketTimeoutException:
                continue
            payload = json.loads(raw)
            if not isinstance(payload, list) or len(payload) < 2:
                continue
            channel = payload[0]
            for side in SIDES:
                if channel == f"{symbol}@{side}":
                    counts[side] += 1
                    if len(samples[side]) < MAX_SAMPLES_PER_CHANNEL:
                        samples[side].append(shape(payload[1]))
    except Exception as exc:
        errors += 1
        print(f"PAYLOAD_PROBE_ERROR symbol={symbol} type={type(exc).__name__}", flush=True)
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
    for side in SIDES:
        print(
            "PAYLOAD_PROBE_RESULT "
            + json.dumps(
                {"symbol": symbol, "channel": side, "messages": counts[side],
                 "samples": samples[side], "errors": errors},
                separators=(",", ":"), ensure_ascii=False,
            ),
            flush=True,
        )


def main():
    print(f"PAYLOAD_PROBE_START url={URL} symbols={','.join(SYMBOLS)} window={WINDOW_SECONDS}s", flush=True)
    with ThreadPoolExecutor(max_workers=len(SYMBOLS)) as pool:
        futures = [pool.submit(probe, symbol) for symbol in SYMBOLS]
        for future in as_completed(futures):
            future.result()
    print("PAYLOAD_PROBE_DONE", flush=True)


if __name__ == "__main__":
    main()
