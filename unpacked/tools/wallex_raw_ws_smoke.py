import json
# Five-minute, concurrent, read-only receive-gap diagnostic.
import statistics
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

from websocket import WebSocketTimeoutException, create_connection

URL = "wss://api.wallex.ir/ws"
SYMBOLS = ("BTCUSDT", "BTCTMN", "ETHTMN", "XPLTMN", "ZILTMN")
SIDES = ("buyDepth", "sellDepth")
WINDOW_SECONDS = 300
RECV_TIMEOUT_SECONDS = 5
MIN_MESSAGES_PER_SIDE = 20
MAX_GAP_ACTIVE_SECONDS = 30.0
P95_GAP_ACTIVE_SECONDS = 10.0


def percentile(values, fraction):
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * fraction))))
    return ordered[index]


def test_symbol(symbol):
    counts = defaultdict(int)
    last_received = {}
    gaps = defaultdict(list)
    other_messages = 0
    other_shapes = []
    errors = 0
    started = time.monotonic()
    deadline = started + WINDOW_SECONDS
    ws = None
    lock = threading.Lock()

    try:
        ws = create_connection(URL, timeout=15, enable_multithread=False)
        ws.settimeout(RECV_TIMEOUT_SECONDS)
        print(f"WALLEX_RAW_WS_START symbol={symbol} connected=true", flush=True)

        for side in SIDES:
            channel = f"{symbol}@{side}"
            ws.send(json.dumps(["subscribe", {"channel": channel}], separators=(",", ":")))
        print(f"WALLEX_RAW_WS_SUBSCRIBED symbol={symbol} channels=2 duration={WINDOW_SECONDS}s", flush=True)

        while time.monotonic() < deadline:
            try:
                message = ws.recv()
            except WebSocketTimeoutException:
                continue
            except Exception as exc:
                errors += 1
                print(f"WALLEX_RAW_WS_CONNECTION_ERROR symbol={symbol} type={type(exc).__name__}", flush=True)
                break

            if not message:
                errors += 1
                print(f"WALLEX_RAW_WS_CLOSED symbol={symbol}", flush=True)
                break

            try:
                payload = json.loads(message)
            except (ValueError, TypeError):
                other_messages += 1
                continue

            if isinstance(payload, list) and len(payload) >= 2 and isinstance(payload[0], str):
                channel = payload[0]
                if channel in (f"{symbol}@buyDepth", f"{symbol}@sellDepth"):
                    now = time.monotonic()
                    counts[channel] += 1
                    previous = last_received.get(channel)
                    if previous is not None:
                        gaps[channel].append(now - previous)
                    last_received[channel] = now
                else:
                    other_messages += 1
            else:
                other_messages += 1
                if len(other_shapes) < 5:
                    descriptor = {"payload_type": type(payload).__name__}
                    if isinstance(payload, list):
                        descriptor["list_length"] = len(payload)
                        descriptor["first_type"] = type(payload[0]).__name__ if payload else "empty"
                        if payload and isinstance(payload[0], str):
                            descriptor["first_token"] = payload[0][:80]
                        if len(payload) > 1:
                            descriptor["second_type"] = type(payload[1]).__name__
                            if isinstance(payload[1], dict):
                                descriptor["second_keys"] = sorted(str(k) for k in payload[1].keys())[:20]
                    elif isinstance(payload, dict):
                        descriptor["keys"] = sorted(str(k) for k in payload.keys())[:20]
                    other_shapes.append(descriptor)
    except Exception as exc:
        errors += 1
        print(f"WALLEX_RAW_WS_CONNECT_ERROR symbol={symbol} type={type(exc).__name__}", flush=True)
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    elapsed = time.monotonic() - started
    side_results = {}
    for side in SIDES:
        channel = f"{symbol}@{side}"
        samples = gaps[channel]
        side_results[side] = {
            "messages": counts[channel],
            "max_gap": max(samples) if samples else 0.0,
            "p95_gap": percentile(samples, 0.95),
            "median_gap": statistics.median(samples) if samples else 0.0,
        }
        print(
            f"WALLEX_RAW_WS_SIDE symbol={symbol} channel={side} "
            f"messages={counts[channel]} max_gap_s={side_results[side]['max_gap']:.1f} "
            f"p95_gap_s={side_results[side]['p95_gap']:.1f} "
            f"median_gap_s={side_results[side]['median_gap']:.1f}",
            flush=True,
        )

    active = (
        errors == 0
        and all(
            side_results[side]["messages"] >= MIN_MESSAGES_PER_SIDE
            and side_results[side]["max_gap"] <= MAX_GAP_ACTIVE_SECONDS
            and side_results[side]["p95_gap"] <= P95_GAP_ACTIVE_SECONDS
            for side in SIDES
        )
    )
    has_data = all(side_results[side]["messages"] > 0 for side in SIDES)
    status = "ACTIVE" if active else ("LOW_ACTIVITY" if errors == 0 and has_data else "ERROR")
    print(
        f"WALLEX_RAW_WS_SUMMARY symbol={symbol} elapsed_s={elapsed:.1f} "
        f"buyDepth={counts[f'{symbol}@buyDepth']} sellDepth={counts[f'{symbol}@sellDepth']} "
        f"other_messages={other_messages} other_shapes={json.dumps(other_shapes, separators=(",", ":"))} connection_errors={errors} "
        f"min_messages_per_side={MIN_MESSAGES_PER_SIDE} "
        f"max_gap_limit_s={MAX_GAP_ACTIVE_SECONDS:.1f} "
        f"p95_gap_limit_s={P95_GAP_ACTIVE_SECONDS:.1f} result={status}",
        flush=True,
    )
    return symbol, status, errors


def main():
    print(
        f"WALLEX_RAW_WS_STABILITY_TEST url={URL} symbols={','.join(SYMBOLS)} "
        f"window_per_symbol={WINDOW_SECONDS}s mode=parallel",
        flush=True,
    )
    results = {}
    with ThreadPoolExecutor(max_workers=len(SYMBOLS)) as pool:
        futures = {pool.submit(test_symbol, symbol): symbol for symbol in SYMBOLS}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                results[symbol] = future.result()
            except Exception as exc:
                print(f"WALLEX_RAW_WS_UNHANDLED symbol={symbol} type={type(exc).__name__}", flush=True)
                results[symbol] = (symbol, False, 1)

    active = sum(1 for _, status, _ in results.values() if status == "ACTIVE")
    print(
        "WALLEX_RAW_WS_FINAL "
        + " ".join(f"{symbol}={status}" for symbol, status, _ in results.values())
        + f" active={active}/{len(SYMBOLS)}",
        flush=True,
    )
    if results.get("BTCUSDT", ("", "ERROR", 1))[2] != 0:
        raise SystemExit("Control symbol BTCUSDT had a connection error; endpoint/test environment unstable")


if __name__ == "__main__":
    main()
