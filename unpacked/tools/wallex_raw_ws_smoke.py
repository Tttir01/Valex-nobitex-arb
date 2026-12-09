import json
import time
from collections import Counter

from websocket import create_connection

URL = "wss://api.wallex.ir/ws"
SYMBOLS = ("BTCUSDT", "BTCTMN", "ETHTMN", "XPLTMN")
SIDES = ("buyDepth", "sellDepth")
WINDOW_SECONDS = 12
META_WORDS = ("timestamp", "time", "ts", "sequence", "seq", "nonce", "updateid")


def inspect_payload_metadata(data):
    """Return structure and timestamp/sequence fields without logging prices or sizes."""
    kinds = set()
    dict_shapes = []
    metadata = []
    stack = [("data", data)]
    visited = 0

    while stack and visited < 100:
        path, value = stack.pop()
        visited += 1
        kinds.add(type(value).__name__)

        if isinstance(value, dict):
            if len(dict_shapes) < 6:
                dict_shapes.append(f"{path}:[{','.join(sorted(str(key) for key in value.keys())[:20])}]")
            for key, child in value.items():
                key_text = str(key)
                key_lower = key_text.lower()
                child_path = f"{path}.{key_text}"
                if any(word in key_lower for word in META_WORDS):
                    safe_value = str(child)[:100]
                    age = ""
                    if isinstance(child, (int, float)) and not isinstance(child, bool):
                        numeric = float(child)
                        epoch = numeric / 1000 if numeric > 10_000_000_000 else numeric
                        if 1_500_000_000 <= epoch <= 4_000_000_000:
                            age = f" age_seconds={time.time() - epoch:.1f}"
                    metadata.append(f"{child_path}={safe_value}{age}")
                if isinstance(child, (dict, list)):
                    stack.append((child_path, child))
        elif isinstance(value, list):
            for index, child in enumerate(value[:20]):
                if isinstance(child, (dict, list)):
                    stack.append((f"{path}[{index}]", child))

    return ",".join(sorted(kinds)), ";".join(dict_shapes) or "none", ";".join(metadata[:20]) or "none"


def test_symbol(symbol):
    counts = Counter()
    sampled_channels = set()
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
            except (ValueError, TypeError):
                other_messages += 1
                continue

            if isinstance(payload, list) and len(payload) >= 2 and isinstance(payload[0], str):
                channel = payload[0]
                if channel in (f"{symbol}@buyDepth", f"{symbol}@sellDepth"):
                    counts[channel] += 1
                    if channel not in sampled_channels:
                        kinds, keys, metadata = inspect_payload_metadata(payload[1])
                        print(
                            f"WALLEX_RAW_WS_PAYLOAD_META symbol={symbol} channel={channel} "
                            f"data_types={kinds} dict_shapes={keys} metadata={metadata}"
                        )
                        sampled_channels.add(channel)
                else:
                    other_messages += 1
            else:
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
        "WALLEX_RAW_WS_METADATA_TEST "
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
