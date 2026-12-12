"""Read-only diagnostic for Wallex raw WebSocket trade channels.

Protocol is based on observed diagnostic traffic and an unofficial client.
This tool only counts matching trade messages; it never places orders and
never stores or prints trade payload contents.
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from typing import Any, Callable

WS_URL = "wss://api.wallex.ir/ws"
DEFAULT_SYMBOLS = ("FETTMN", "FILTMN", "XPLTMN")


class WallexTradeWsDiagnostic:
    def __init__(
        self,
        symbols: list[str] | tuple[str, ...],
        ws_factory: Callable[..., Any] | None = None,
        ws_url: str = WS_URL,
        socket_timeout: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        normalized = tuple(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
        if not normalized or socket_timeout <= 0:
            raise ValueError("at least one symbol and positive socket_timeout are required")
        self.symbols = normalized
        self.ws_url = ws_url
        self.socket_timeout = float(socket_timeout)
        self.clock = clock
        self.ws_factory = ws_factory or self._default_factory
        self.stats = {s: {"messages": 0, "first_received_monotonic": None,
                          "last_received_monotonic": None} for s in normalized}

    @staticmethod
    def _default_factory(url: str, timeout: float) -> Any:
        try:
            from websocket import create_connection
        except ImportError as exc:
            raise RuntimeError("websocket-client is required for this diagnostic") from exc
        return create_connection(url, timeout=timeout, enable_multithread=True)

    def subscribe(self, ws: Any) -> None:
        for symbol in self.symbols:
            ws.send(json.dumps(
                ["subscribe", {"channel": f"{symbol}@trade"}],
                separators=(",", ":"),
            ))

    def handle_message(self, raw: Any) -> bool:
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", errors="strict")
            payload = json.loads(raw) if isinstance(raw, str) else None
        except (UnicodeDecodeError, TypeError, ValueError):
            return False
        if not isinstance(payload, list) or len(payload) != 2:
            return False
        channel, _data = payload
        if not isinstance(channel, str) or not channel.endswith("@trade"):
            return False
        symbol = channel[:-6].upper()
        if symbol not in self.stats:
            return False
        now = self.clock()
        item = self.stats[symbol]
        item["messages"] += 1
        if item["first_received_monotonic"] is None:
            item["first_received_monotonic"] = now
        item["last_received_monotonic"] = now
        return True

    def run(self, duration_seconds: float = 120.0,
            stop_event: threading.Event | None = None) -> dict:
        if duration_seconds <= 0 or duration_seconds > 300:
            raise ValueError("duration_seconds must be between 0 and 300")
        ws = None
        started = self.clock()
        deadline = started + duration_seconds
        errors = 0
        try:
            ws = self.ws_factory(self.ws_url, self.socket_timeout)
            self.subscribe(ws)
            while self.clock() < deadline and (stop_event is None or not stop_event.is_set()):
                try:
                    raw = ws.recv()
                except Exception as exc:
                    if exc.__class__.__name__ in {"WebSocketTimeoutException", "TimeoutError"}:
                        continue
                    errors += 1
                    break
                if raw in (None, "", b""):
                    errors += 1
                    break
                self.handle_message(raw)
        finally:
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    errors += 1
        ended = self.clock()
        results = {}
        for symbol, item in self.stats.items():
            last = item["last_received_monotonic"]
            results[symbol] = {
                "trade_messages": item["messages"],
                "first_message_after_seconds": (
                    round(item["first_received_monotonic"] - started, 3)
                    if item["first_received_monotonic"] is not None else None
                ),
                "last_message_age_seconds": (
                    round(ended - last, 3) if last is not None else None
                ),
            }
        return {
            "mode": "READ_ONLY_DIAGNOSTIC",
            "duration_seconds": round(ended - started, 3),
            "symbols": results,
            "socket_errors": errors,
            "payloads_logged": False,
            "orders_submitted": 0,
            "protocol_status": "UNOFFICIAL_OBSERVED_PROTOCOL_NOT_FORMALLY_VERIFIED",
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Wallex trade WS diagnostic")
    parser.add_argument("--symbols", nargs="+", default=list(DEFAULT_SYMBOLS))
    parser.add_argument("--duration", type=float, default=120.0)
    args = parser.parse_args()
    diagnostic = WallexTradeWsDiagnostic(args.symbols)
    print(json.dumps(diagnostic.run(args.duration), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
