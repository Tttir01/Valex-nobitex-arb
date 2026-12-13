"""Read-only Wallex trade diagnostic using the documented Socket.IO protocol.

The official Wallex example uses socket.io-client, emits "subscribe" with a
channel object, and receives "Broadcaster" events. This tool counts matching
events only; it never places orders or stores/prints trade payloads.
"""
from __future__ import annotations
import argparse
import json
import re
import threading
import time
from typing import Any, Callable

WS_URL = "https://api.wallex.ir"
DEFAULT_SYMBOLS = ("FETTMN", "FILTMN", "XPLTMN")



def _safe_exception_chain(exc: BaseException, limit: int = 3) -> list[dict[str, str]]:
    chain = []
    seen = set()
    current = exc
    while current is not None and len(chain) < limit and id(current) not in seen:
        seen.add(id(current))
        message = " ".join(str(current).splitlines())
        if type(current).__name__ == "WebSocketBadStatusException":
            match = re.search(r"Handshake status (\\d{3}) ([A-Za-z ]+)", message)
            message = (f"HTTP {match.group(1)} {match.group(2).strip()}"
                       if match else "WebSocket handshake rejected")
        lower = message.lower()
        for marker in ("token=", "api_key=", "authorization:", "bearer "):
            if marker in lower:
                message = message[:lower.index(marker)] + "[redacted]"
                break
        chain.append({"type": type(current).__name__,
                      "message": message[:200] or "(empty exception message)"})
        current = current.__cause__ or current.__context__
    return chain


class WallexTradeSocketIODiagnostic:
    def __init__(self, symbols: list[str] | tuple[str, ...],
                 client_factory: Callable[[], Any] | None = None,
                 ws_url: str = WS_URL,
                 clock: Callable[[], float] = time.monotonic,
                 sleeper: Callable[[float], None] = time.sleep) -> None:
        normalized = tuple(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
        if not normalized:
            raise ValueError("at least one symbol is required")
        self.symbols = normalized
        self.ws_url = ws_url
        self.clock = clock
        self.sleeper = sleeper
        self.client_factory = client_factory or self._default_factory
        self.stats = {s: {"messages": 0, "first_received_monotonic": None,
                          "last_received_monotonic": None} for s in normalized}

    @staticmethod
    def _default_factory() -> Any:
        try:
            import socketio
        except ImportError as exc:
            raise RuntimeError("python-socketio[client] is required") from exc
        return socketio.Client(reconnection=False, logger=False, engineio_logger=False)

    def handle_broadcaster(self, channel: Any, data: Any) -> bool:
        if not isinstance(channel, str) or not channel.endswith("@trade"):
            return False
        symbol = channel[:-6].upper()
        if symbol not in self.stats or not isinstance(data, (dict, list)):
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
        client = self.client_factory()
        errors = 0
        error_type = None
        error_message = None
        error_stage = None
        error_chain = []
        started = self.clock()
        connected = False

        def on_connect() -> None:
            nonlocal connected
            connected = True
            for symbol in self.symbols:
                client.emit("subscribe", {"channel": f"{symbol}@trade"})

        client.on("connect", on_connect)
        client.on("Broadcaster", self.handle_broadcaster)
        try:
            client.connect(self.ws_url, transports=["websocket"], wait_timeout=10)
            deadline = started + duration_seconds
            while self.clock() < deadline and (stop_event is None or not stop_event.is_set()):
                self.sleeper(min(0.1, max(0.0, deadline - self.clock())))
        except Exception as exc:
            errors += 1
            error_type = type(exc).__name__
            error_chain = _safe_exception_chain(exc)
            # Keep diagnostic text short and redact likely credentials/tokens.
            safe_message = " ".join(str(exc).splitlines())
            for marker in ("token=", "api_key=", "authorization:", "bearer "):
                if marker in safe_message.lower():
                    safe_message = safe_message[:safe_message.lower().index(marker)] + "[redacted]"
                    break
            error_message = safe_message[:240] or "(empty exception message)"
            error_stage = "connect_or_receive"
        finally:
            try:
                if getattr(client, "connected", connected):
                    client.disconnect()
            except Exception as exc:
                errors += 1
                if error_type is None:
                    error_type = type(exc).__name__
                    error_message = (" ".join(str(exc).splitlines())[:240]
                                     or "(empty exception message)")
                    error_stage = "disconnect"

        ended = self.clock()
        results = {}
        for symbol, item in self.stats.items():
            last = item["last_received_monotonic"]
            results[symbol] = {
                "trade_messages": item["messages"],
                "first_message_after_seconds": (
                    round(item["first_received_monotonic"] - started, 3)
                    if item["first_received_monotonic"] is not None else None),
                "last_message_age_seconds": round(ended - last, 3) if last is not None else None,
            }
        return {"mode": "READ_ONLY_DIAGNOSTIC",
                "protocol": "DOCUMENTED_SOCKET_IO_BROADCASTER",
                "duration_seconds": round(ended - started, 3),
                "connected": bool(connected), "symbols": results,
                "socket_errors": errors, "socket_error_type": error_type,
                "socket_error_message": error_message, "socket_error_stage": error_stage,
                "socket_error_chain": error_chain,
                "payloads_logged": False, "orders_submitted": 0}


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Wallex Socket.IO trade diagnostic")
    parser.add_argument("--symbols", nargs="+", default=list(DEFAULT_SYMBOLS))
    parser.add_argument("--duration", type=float, default=120.0)
    args = parser.parse_args()
    print(json.dumps(WallexTradeSocketIODiagnostic(args.symbols).run(args.duration),
                     ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
