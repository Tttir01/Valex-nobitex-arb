"""Read-only diagnostic for Wallex REST and Socket.IO public streams."""
from __future__ import annotations

import argparse
import logging
import sys
import time

import requests
import socketio

URL = "https://api.wallex.ir"
SYMBOL = "BTCUSDT"
log = logging.getLogger("wallex_socketio_smoke")


def probe_handshakes() -> None:
    session = requests.Session()
    session.headers.update({"User-Agent": "WallexReadOnlySocketProbe/1.0"})
    try:
        rest = session.get(URL + "/v2/depth/all", timeout=8)
        log.info("REST_PROBE status=%d", rest.status_code)
    except Exception as exc:
        log.error("REST_PROBE_FAILED type=%s detail=%s", type(exc).__name__, str(exc)[:160])

    # Engine.IO v3 is expected for Socket.IO 2.x; EIO=4 is diagnostic only.
    for path in ("/socket.io/", "/socket.io"):
        for eio in ("3", "4"):
            try:
                response = session.get(
                    URL + path,
                    params={"EIO": eio, "transport": "polling", "t": "readonlyprobe"},
                    timeout=8,
                )
                body = response.text[:160].replace("\n", " ")
                log.info("POLLING_PROBE path=%s EIO=%s status=%d body=%s",
                         path, eio, response.status_code, body)
            except Exception as exc:
                log.error("POLLING_PROBE_FAILED path=%s EIO=%s type=%s detail=%s",
                          path, eio, type(exc).__name__, str(exc)[:160])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=20)
    args = parser.parse_args()
    if not 5 <= args.seconds <= 45:
        parser.error("--seconds must be between 5 and 45")

    probe_handshakes()

    client = socketio.Client(reconnection=False, logger=False, engineio_logger=False)
    counts = {"buyDepth": 0, "sellDepth": 0, "trade": 0, "marketCap": 0}
    connected = False

    @client.event
    def connect():
        nonlocal connected
        connected = True
        log.info("SOCKET_CONNECTED transport=%s", client.transport())
        for suffix in counts:
            channel = f"{SYMBOL}@{suffix}"
            client.emit("subscribe", {"channel": channel})
            log.info("SUBSCRIBED channel=%s", channel)

    @client.on("Broadcaster")
    def on_broadcaster(*args):
        if not args:
            return
        channel = str(args[0])
        for suffix in counts:
            if channel == f"{SYMBOL}@{suffix}":
                counts[suffix] += 1
                break

    @client.event
    def connect_error(data):
        log.error("SOCKET_CONNECT_ERROR type=%s detail=%s", type(data).__name__, str(data)[:200])

    @client.event
    def disconnect():
        log.info("SOCKET_DISCONNECTED")

    try:
        log.info("CONNECTING url=%s symbol=%s duration=%ss", URL, SYMBOL, args.seconds)
        client.connect(URL, transports=["websocket"])
        deadline = time.monotonic() + args.seconds
        while time.monotonic() < deadline and client.connected:
            client.sleep(0.25)
    except Exception as exc:
        log.error("SOCKET_TEST_FAILED type=%s detail=%s", type(exc).__name__, str(exc)[:200])
        return 2
    finally:
        if client.connected:
            client.disconnect()

    log.info("SOCKET_COUNTS symbol=%s buyDepth=%d sellDepth=%d trade=%d",
             SYMBOL, counts["buyDepth"], counts["sellDepth"], counts["trade"])
    if not connected or counts["buyDepth"] + counts["sellDepth"] == 0:
        log.error("SOCKET_TEST_FAILED reason=no_depth_updates")
        return 1
    log.info("SOCKET_TEST_PASSED read_only=true")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sys.exit(main())
