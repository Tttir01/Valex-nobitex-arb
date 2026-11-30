"""Risk manager: daily loss cap, max concurrent orders, cooldown, auto-stop."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

log = logging.getLogger("live.risk")


@dataclass
class RiskState:
    daily_pnl: float = 0.0
    trade_count: int = 0
    last_trade_ts: float = 0.0
    active_orders: int = 0
    stopped: bool = False
    stop_reason: str = ""


class RiskManager:
    def __init__(self,
                 max_daily_loss: float = 500_000,
                 max_concurrent: int = 2,
                 cooldown_s: int = 30,
                 stop_on_loss: bool = True) -> None:
        self.max_daily_loss = max_daily_loss
        self.max_concurrent = max_concurrent
        self.cooldown_s = cooldown_s
        self.stop_on_loss = stop_on_loss
        self.state = RiskState()

    def can_trade(self) -> tuple[bool, str]:
        s = self.state
        if s.stopped:
            return False, f"auto-stop: {s.stop_reason}"
        if s.active_orders >= self.max_concurrent:
            return False, f"max concurrent ({self.max_concurrent})"
        elapsed = time.time() - s.last_trade_ts
        if elapsed < self.cooldown_s:
            return False, f"cooldown ({int(self.cooldown_s - elapsed)}s left)"
        if self.stop_on_loss and s.daily_pnl <= -self.max_daily_loss:
            s.stopped = True
            s.stop_reason = f"daily loss cap ({s.daily_pnl:.0f})"
            log.warning("AUTO-STOP: %s", s.stop_reason)
            return False, s.stop_reason
        return True, "ok"

    def on_trade_opened(self) -> None:
        self.state.active_orders += 1
        self.state.last_trade_ts = time.time()

    def on_trade_closed(self, pnl: float) -> None:
        s = self.state
        s.active_orders = max(0, s.active_orders - 1)
        s.trade_count += 1
        s.daily_pnl += pnl
        log.info("P&L %+.0f  daily %+.0f  trades %d",
                 pnl, s.daily_pnl, s.trade_count)

    def reset_daily(self) -> None:
        self.state.daily_pnl = 0.0
        self.state.trade_count = 0
        self.state.stopped = False
        self.state.stop_reason = ""
        log.info("Daily risk state reset")