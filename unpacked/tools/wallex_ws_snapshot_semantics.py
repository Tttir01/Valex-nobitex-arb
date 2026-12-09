"""Read-only diagnostic: determine whether Wallex raw WS depth messages are full snapshots."""
import hashlib
import json
import statistics
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from websocket import WebSocketTimeoutException, create_connection

URL = "wss://api.wallex.ir/ws"
SYMBOLS = ("BTCTMN", "XPLTMN")
SIDES = ("buyDepth", "sellDepth")
WINDOW_SECONDS = 300
RECV_TIMEOUT_SECONDS = 4
TIMESTAMP_KEYS = {"timestamp", "time", "ts", "sequence", "seq", "nonce", "updateid", "u"}


def inspect_keys(value, found=None):
    found = found if found is not None else set()
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).lower().replace("_", "")
            if normalized in TIMESTAMP_KEYS:
                found.add(str(key))
            inspect_keys(item, found)
    elif isinstance(value, list):
        for item in value[:100]:
            inspect_keys(item, found)
    return found


def probe(symbol):
    stats = {
        side: {
            "messages": 0, "hashes": set(), "lengths": Counter(),
            "row_key_sets": Counter(), "top_samples": [], "identical_consecutive": 0,
            "timestamp_keys": set(), "gaps": [], "last_at": None,
        } for side in SIDES
    }
    errors = 0
    started = time.monotonic()
    deadline = started + WINDOW_SECONDS
    ws = None
    try:
        ws = create_connection(URL, timeout=15)
        ws.settimeout(RECV_TIMEOUT_SECONDS)
        print(f"SNAPSHOT_PROBE_CONNECTED symbol={symbol}", flush=True)
        for side in SIDES:
            ws.send(json.dumps(["subscribe", {"channel": f"{symbol}@{side}"}], separators=(",", ":")))
        while time.monotonic() < deadline:
            try:
                raw = ws.recv()
            except WebSocketTimeoutException:
                continue
            payload = json.loads(raw)
            if not isinstance(payload, list) or len(payload) < 2:
                continue
            channel, data = payload[0], payload[1]
            for side in SIDES:
                if channel != f"{symbol}@{side}":
                    continue
                item = stats[side]
                now = time.monotonic()
                item["messages"] += 1
                if item["last_at"] is not None:
                    item["gaps"].append(now - item["last_at"])
                item["last_at"] = now
                canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
                if item.get("last_hash") == digest:
                    item["identical_consecutive"] += 1
                item["last_hash"] = digest
                item["hashes"].add(digest)
                if isinstance(data, list):
                    item["lengths"][len(data)] += 1
                    if data and isinstance(data[0], dict):
                        item["row_key_sets"][",".join(sorted(map(str, data[0].keys())))] += 1
                        top = {k: data[0].get(k) for k in ("price", "quantity", "sum") if k in data[0]}
                        if len(item["top_samples"]) < 3 or item["top_samples"][-1] != top:
                            if len(item["top_samples"]) < 6:
                                item["top_samples"].append(top)
                item["timestamp_keys"].update(inspect_keys(data))
    except Exception as exc:
        errors += 1
        print(f"SNAPSHOT_PROBE_ERROR symbol={symbol} type={type(exc).__name__}", flush=True)
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    elapsed = time.monotonic() - started
    for side in SIDES:
        item = stats[side]
        gaps = item["gaps"]
        result = {
            "symbol": symbol, "channel": side, "messages": item["messages"],
            "unique_payload_hashes": len(item["hashes"]),
            "identical_consecutive": item["identical_consecutive"],
            "data_array_lengths": dict(item["lengths"]),
            "first_row_key_sets": dict(item["row_key_sets"]),
            "top_level_samples": item["top_samples"],
            "timestamp_or_sequence_keys": sorted(item["timestamp_keys"]),
            "max_receive_gap_s": round(max(gaps), 2) if gaps else None,
            "p95_receive_gap_s": round(sorted(gaps)[min(len(gaps)-1, int((len(gaps)-1)*0.95))], 2) if gaps else None,
            "errors": errors, "elapsed_s": round(elapsed, 1),
        }
        print("SNAPSHOT_PROBE_RESULT " + json.dumps(result, separators=(",", ":"), ensure_ascii=False), flush=True)
    return symbol, errors


def main():
    print(f"SNAPSHOT_PROBE_START url={URL} symbols={','.join(SYMBOLS)} window={WINDOW_SECONDS}s", flush=True)
    with ThreadPoolExecutor(max_workers=len(SYMBOLS)) as pool:
        futures = [pool.submit(probe, symbol) for symbol in SYMBOLS]
        results = [future.result() for future in as_completed(futures)]
    print(f"SNAPSHOT_PROBE_DONE symbols={len(results)} connection_errors={sum(e for _, e in results)}", flush=True)
    if any(errors for _, errors in results):
        raise SystemExit("One or more read-only WebSocket probes failed")


if __name__ == "__main__":
    main()
