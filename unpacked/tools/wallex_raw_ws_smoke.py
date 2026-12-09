import json
import time
from collections import Counter

from websocket import create_connection

URL = "wss://api.wallex.ir/ws"
SYMBOLS = ("BTCUSDT", "XPLTMN")
SIDES = ("buyDepth", "sellDepth")
WINDOW_SECONDS = 12


def test_symbol(symbol):
    counts = Counter()
    malformed = 0
    started = time.monotonic()
    ws = create_connection(URL, timeout=10, enable_multithread=False)
    ws.settimeout(2)
    print(f"WALLEX_RAW_WS_SYMBOL_START symbol={symbol} connected=true")

    for side in SIDES:
        channel = f"{symbol}@{side}"
        frame = ["subscribe", {"channel": channel}]
        ws.send(json.dumps(frame, separators=(",", ":")))
    print(f"WALLEX_RAW_WS_SUBSCRIBE symbol={symbol} channels=2")

    deadline = started + WINDOW_SECONDS
    try:
        while time.monotonic() < deadline:
            try:
                message = ws.recv()
            except Exception as exc:
                if "timed out" in str(exc).lower():
                    continue
                raise

            if not message:
                print(f"WALLEX_RAW_WS_CLOSED symbol={symbol}")
                break

            try:
                payload = json.loads(message)
                if isinstance(payload, list) and payload and isinstance(payload[0], str):
                    channel = payload[0]
                    if channel.startswith(symbol + "@"):
                        counts[channel] += 1
                    else:
                        malformed += 1
                else:
                    malformed += 1
            except (ValueError, TypeError):
                malformed += 1

    finally:
        ws.close()

    elapsed = time.monotonic() - started
    buy = counts.get(f"{symbol}@buyDepth", 0)
    sell = counts.get(f"{symbol}@sellDepth", 0)
    print(
        f"WALLEX_RAW_WS_SYMBOL_SUMMARY symbol={symbol} "
        f"buyDepth={buy} sellDepth={sell} other_or_unparsed={malformed} "
        f"elapsed={elapsed:.1f}s"
    )
    return buy > 0 and sell > 0


def main():
    print(
        "WALLEX_RAW_WS_ISOLATED_TEST "
        "url=wss://api.wallex.ir/ws symbols=BTCUSDT,XPLTMN "
        f"window_per_symbol={WINDOW_SECONDS}s"
    )
    results = {}
    for symbol in SYMBOLS:
        try:
            results[symbol] = test_symbol(symbol)
        except Exception as exc:
            # Never print headers, credentials, or complete connection objects.
            print(f"WALLEX_RAW_WS_SYMBOL_ERROR symbol={symbol} type={type(exc).__name__}")
            results[symbol] = False

    passed = sum(1 for value in results.values() if value)
    print(
        "WALLEX_RAW_WS_FINAL "
        + " ".join(f"{symbol}={'PASS' if ok else 'NO_DATA'}" for symbol, ok in results.items())
        + f" passed={passed}/{len(results)}"
    )
    if not results.get("BTCUSDT", False):
        raise SystemExit("Control symbol BTCUSDT failed; test environment or endpoint may be unstable")


if __name__ == "__main__":
    main()
