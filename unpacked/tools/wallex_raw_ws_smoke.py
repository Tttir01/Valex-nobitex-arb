import json
import time
from websocket import create_connection

URL = "wss://api.wallex.ir/ws"
SYMBOLS = ("XPLTMN", "BTCUSDT")
WINDOW_SECONDS = 20

def main():
    started = time.monotonic()
    received = 0
    print("WALLEX_RAW_WS_TEST start url=wss://api.wallex.ir/ws symbols=XPLTMN,BTCUSDT")
    try:
        ws = create_connection(URL, timeout=10, enable_multithread=False)
        print("WALLEX_RAW_WS_HANDSHAKE connected=true")
        ws.settimeout(2)
        for symbol in SYMBOLS:
            for side in ("buyDepth", "sellDepth"):
                frame = ["subscribe", {"channel": f"{symbol}@{side}"}]
                ws.send(json.dumps(frame, separators=(",", ":")))
        print("WALLEX_RAW_WS_SUBSCRIBE sent=4")
        deadline = started + WINDOW_SECONDS
        while time.monotonic() < deadline:
            try:
                message = ws.recv()
            except Exception as exc:
                if "timed out" in str(exc).lower():
                    continue
                raise
            if not message:
                print("WALLEX_RAW_WS_CLOSED")
                break
            received += 1
            # Do not dump full market payloads; retain only a short sanitized preview.
            preview = str(message).replace("\\n", " ")[:240]
            print(f"WALLEX_RAW_WS_MESSAGE index={received} preview={preview!r}")
        ws.close()
        print(f"WALLEX_RAW_WS_SUMMARY connected=true messages={received} elapsed={time.monotonic()-started:.1f}s")
        if received == 0:
            raise SystemExit("Connected but no subscription messages received")
    except SystemExit:
        raise
    except Exception as exc:
        # Avoid printing headers, tokens, or full connection objects.
        print(f"WALLEX_RAW_WS_ERROR type={type(exc).__name__} detail={str(exc)[:300]}")
        raise SystemExit(1)

if __name__ == "__main__":
    main()
