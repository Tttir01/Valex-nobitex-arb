"""
Risk manager: enforces daily loss cap, max concurrent orders,
cooldown between trades, and auto-stop on breach.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

from config import (
    MAX_DAILY_LOSS,
    MAX_CONCURRENT_ORDERS,
    COOLDOWN_SECONDS,
    STOP_ON_LOSS,
)


@dataclass
class RiskState:
    daily_pnl: float = 0.0
    trade_count: int = 0
    last_trade_ts: float = 0.0
    active_orders: int = 0
    stopped: bool = False
    stop_reason: str = ""

    def reset_daily(self) -> None:
        self.daily_pnl = 0.0
        self.trade_count = 0
        self.stopped = False
        self.stop_reason = ""


class RiskManager:
    def __init__(self) -> None:
        self.state = RiskState()

    # ── checks ───────────────────────────────────────────────────────────

    def can_trade(self) -> tuple[bool, str]:
        if self.state.stopped:
            return False, f"auto-stop active: {self.state.stop_reason}"
        if self.state.active_orders >= MAX_CONCURRENT_ORDERS:
            return False, f"max concurrent orders ({MAX_CONCURRENT_ORDERS}) reached"
        elapsed = time.time() - self.state.last_trade_ts
        if elapsed < COOLDOWN_SECONDS:
            remaining = int(COOLDOWN_SECONDS - elapsed)
            return False, f"cooldown active ({remaining}s left)"
        if self.state.daily_pnl <= -MAX_DAILY_LOSS and STOP_ON_LOSS:
            self.state.stopped = True
            self.state.stop_reason = f"daily loss cap hit ({self.state.daily_pnl:.0f})"
            return False, self.state.stop_reason
        return True, "ok"

    # ── accounting ───────────────────────────────────────────────────────

    def on_trade_opened(self) -> None:
        self.state.active_orders += 1
        self.state.last_trade_ts = time.time()

    def on_trade_closed(self, pnl: float) -> None:
        self.state.active_orders = max(0, self.state.active_orders - 1)
        self.state.trade_count += 1
        self.state.daily_pnl += pnl

    def force_stop(self, reason: str) -> None:
        self.state.stopped = True
        self.state.stop_reason = reason