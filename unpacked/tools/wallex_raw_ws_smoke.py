import json
import time
from collections import Counter

from websocket import create_connection

URL = "wss://api.wallex.ir/ws"
# BTCUSDT is the known-good control; the TMN pairs test whether the issue
# is specific to XPLTMN or affects Toman-denominated market channels.
SYMBOLS = ("BTCUSDT", "BTCTMN", "ETHTMN", "XPLTMN")
SIDES = ("buyDepth", "sellDepth")
WINDOW_SECONDS = 12


def test_symbol(symbol):
    counts = Counter()
    other_messages = 0
    started = time.monotonic()
    ws = create_connection(URL, timeout=10, enable_multithread=False)
    ws.settimeout(2)
    print(f"WALLEX_RAW_WS_SYMBOL_START symbol={symbol} connected=true")

    for side in SIDES:
        channel = f"{symbol}@{side}"
        ws.send(json.dumps(["subscribe", {"channel": channel}], separators=(",", ":")))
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
                    if channel in (f"{symbol}@buyDepth", f"{symbol}@sellDepth"):
                        counts[channel] += 1
                    else:
                        other_messages += 1
                else:
                    other_messages += 1
            except (ValueError, TypeError):
                other_messages += 1
    finally:
        ws.close()

    buy = counts.get(f"{symbol}@buyDepth", 0)
    sell = counts.get(f"{symbol}@sellDepth", 0)
    print(
        f"WALLEX_RAW_WS_SYMBOL_SUMMARY symbol={symbol} buyDepth={buy} "
        f"sellDepth={sell} other_messages={other_messages} "
        f"elapsed={time.monotonic()-started:.1f}s"
    )
    return buy > 0 and sell > 0


def main():
    print(
        "WALLEX_RAW_WS_MARKET_MATRIX "
        f"url={URL} symbols={','.join(SYMBOLS)} window_per_symbol={WINDOW_SECONDS}s"
    )
    results = {}
    for symbol in SYMBOLS:
        try:
            results[symbol] = test_symbol(symbol)
        except Exception as exc:
            print(f"WALLEX_RAW_WS_SYMBOL_ERROR symbol={symbol} type={type(exc).__name__}")
            results[symbol] = False

    passed = sum(results.values())
    print(
        "WALLEX_RAW_WS_FINAL "
        + " ".join(f"{symbol}={'PASS' if ok else 'NO_DATA'}" for symbol, ok in results.items())
        + f" passed={passed}/{len(results)}"
    )
    if not results.get("BTCUSDT", False):
        raise SystemExit("Control symbol BTCUSDT failed; endpoint/test environment unstable")


if __name__ == "__main__":
    main()
