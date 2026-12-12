"""Diagnostic-only raw Wallex WS transport feeding the paper adapter.

The raw endpoint/protocol is based on observed diagnostic traffic and an
unofficial client, not a verified official Wallex WS contract. Never use this
module for order execution or production trading.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable

WS_URL = "wss://api.wallex.ir/ws"


class WallexWsTransport:
    def __init__(
        self,
        adapter: Any,
        symbol: str,
        ws_factory: Callable[..., Any] | None = None,
        ws_url: str = WS_URL,
        socket_timeout: float = 2.0,
    ) -> None:
        if not symbol or socket_timeout <= 0:
            raise ValueError("symbol and positive socket_timeout are required")
        self.adapter = adapter
        self.symbol = symbol.upper()
        self.ws_url = ws_url
        self.socket_timeout = float(socket_timeout)
        self._ws_factory = ws_factory or self._default_factory

    @staticmethod
    def _default_factory(url: str, timeout: float) -> Any:
        try:
            from websocket import create_connection
        except ImportError as exc:
            raise RuntimeError(
                "websocket-client is required only for this diagnostic transport"
            ) from exc
        return create_connection(url, timeout=timeout, enable_multithread=True)

    def _subscribe(self, ws: Any) -> None:
        for side in ("buyDepth", "sellDepth"):
            message = ["subscribe", {"channel": f"{self.symbol}@{side}"}]
            ws.send(json.dumps(message, separators=(",", ":")))

    def _handle_message(self, raw: Any) -> bool:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="strict")
        if not isinstance(raw, str) or not raw:
            return False
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            return False
        if not isinstance(payload, list) or len(payload) != 2:
            return False
        channel, rows = payload
        if not isinstance(channel, str) or not isinstance(rows, list):
            return False
        return bool(self.adapter.ingest(channel, rows))

    def run_once(self, stop_event: threading.Event | None = None) -> int:
        """Run one socket session; always invalidate WS cache on session exit."""
        ws = None
        accepted = 0
        try:
            ws = self._ws_factory(self.ws_url, self.socket_timeout)
            self.adapter.mark_connected()
            self._subscribe(ws)
            while stop_event is None or not stop_event.is_set():
                try:
                    raw = ws.recv()
                except Exception as exc:
                    # websocket-client uses WebSocketTimeoutException, which is
                    # not consistently derived from TimeoutError across versions.
                    if exc.__class__.__name__ in {
                        "WebSocketTimeoutException", "TimeoutError"
                    }:
                        continue
                    raise
                if raw in (None, "", b""):
                    raise ConnectionError("Wallex WS closed the connection")
                if self._handle_message(raw):
                    accepted += 1
            return accepted
        finally:
            self.adapter.mark_disconnected()
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass

    def run_forever(
        self,
        stop_event: threading.Event,
        reconnect_delay: float = 2.0,
        on_error: Callable[[Exception], None] | None = None,
    ) -> int:
        """Reconnect until stopped. Returns accepted WS message count."""
        if reconnect_delay < 0:
            raise ValueError("reconnect_delay cannot be negative")
        accepted_total = 0
        while not stop_event.is_set():
            try:
                accepted_total += self.run_once(stop_event)
            except Exception as exc:
                self.adapter.mark_disconnected()
                if on_error is not None:
                    on_error(exc)
                if stop_event.wait(reconnect_delay):
                    break
        return accepted_total
