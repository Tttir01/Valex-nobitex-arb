"""Paper-only Wallex market-data selector: WS first, REST failover.

This module is deliberately not wired into the production scanner. WS receive
age is a client-side freshness proxy, not an exchange event timestamp.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable


class WallexWsRestAdapter:
    SIDES = ("buyDepth", "sellDepth")

    def __init__(
        self,
        rest_depth: Callable[[str], dict],
        symbol: str,
        max_ws_age_seconds: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not symbol or max_ws_age_seconds <= 0:
            raise ValueError("symbol and positive max_ws_age_seconds are required")
        self._rest_depth = rest_depth
        self.symbol = symbol.upper()
        self.max_ws_age_seconds = float(max_ws_age_seconds)
        self._clock = clock
        self._lock = threading.RLock()
        self._ws_prices: dict[str, float | None] = {side: None for side in self.SIDES}
        self._ws_received_at: dict[str, float | None] = {side: None for side in self.SIDES}
        self._connected = False

    @staticmethod
    def _price(row: Any) -> float | None:
        try:
            raw = row.get("price", row.get("rate")) if isinstance(row, dict) else row[0]
            value = float(raw)
            return value if value > 0 else None
        except (TypeError, ValueError, IndexError, KeyError):
            return None

    @classmethod
    def _best(cls, rows: Any, side: str) -> float | None:
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list):
            return None
        prices = [p for row in rows if (p := cls._price(row)) is not None]
        if not prices:
            return None
        return max(prices) if side == "buyDepth" else min(prices)

    @classmethod
    def _rest_side(cls, payload: Any, side: str) -> float | None:
        candidates = [payload]
        if isinstance(payload, dict):
            for key in ("result", "data"):
                nested = payload.get(key)
                if isinstance(nested, dict):
                    candidates.append(nested)
        keys = ("bids", "bid") if side == "buyDepth" else ("asks", "ask")
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            for key in keys:
                if key in candidate:
                    price = cls._best(candidate[key], side)
                    if price is not None:
                        return price
        return None

    def mark_connected(self) -> None:
        with self._lock:
            self._connected = True

    def mark_disconnected(self) -> None:
        """Invalidate all cached WS values immediately; never reuse pre-outage data."""
        with self._lock:
            self._connected = False
            for side in self.SIDES:
                self._ws_prices[side] = None
                self._ws_received_at[side] = None

    def ingest(self, channel: str, rows: Any) -> bool:
        """Accept only this symbol's known depth channels and record local receive time."""
        expected = {f"{self.symbol}@{side}": side for side in self.SIDES}
        side = expected.get(str(channel))
        price = self._best(rows, side) if side else None
        if side is None or price is None:
            return False
        with self._lock:
            if not self._connected:
                return False
            self._ws_prices[side] = price
            self._ws_received_at[side] = self._clock()
        return True

    def snapshot(self) -> dict:
        """Return a complete, valid two-sided book or raise; each side may fail over independently."""
        now = self._clock()
        with self._lock:
            connected = self._connected
            ws = dict(self._ws_prices)
            received = dict(self._ws_received_at)

        selected: dict[str, float] = {}
        sources: dict[str, str] = {}
        ages: dict[str, float | None] = {}
        rest_payload = None

        for side in self.SIDES:
            stamp = received[side]
            age = now - stamp if stamp is not None else None
            fresh = connected and age is not None and 0 <= age <= self.max_ws_age_seconds
            ages[side] = round(age, 3) if age is not None else None
            if fresh and ws[side] is not None:
                selected[side] = float(ws[side])
                sources[side] = "WS"
                continue
            if rest_payload is None:
                rest_payload = self._rest_depth(self.symbol)
            rest_price = self._rest_side(rest_payload, side)
            if rest_price is None:
                raise RuntimeError(f"no fresh WS or valid REST price for {self.symbol} {side}")
            selected[side] = rest_price
            sources[side] = "REST"

        bid, ask = selected["buyDepth"], selected["sellDepth"]
        if bid <= 0 or ask <= 0 or bid >= ask:
            raise RuntimeError(f"invalid/crossed selected book for {self.symbol}")

        return {
            "symbol": self.symbol,
            "bid": bid,
            "ask": ask,
            "sources": sources,
            "ws_receive_age_seconds": ages,
            "freshness_basis": "local_monotonic_receive_time_not_exchange_timestamp",
        }
