"""In-memory risk gates for paper scanning and future validated execution."""
from __future__ import annotations
import time
from dataclasses import dataclass
from config import MAX_DAILY_LOSS, MAX_CONCURRENT_ORDERS, COOLDOWN_SECONDS, STOP_ON_LOSS

@dataclass
class RiskState:
    daily_pnl: float = 0.0
    trade_count: int = 0
    last_trade_ts: float = 0.0
    active_orders: int = 0
    stopped: bool = False
    stop_reason: str = ""

    def reset_daily(self):
        self.daily_pnl=0.0
        self.trade_count=0
        self.stopped=False
        self.stop_reason=""

class RiskManager:
    def __init__(self, max_daily_loss=MAX_DAILY_LOSS,
                 max_concurrent=MAX_CONCURRENT_ORDERS,
                 cooldown_s=COOLDOWN_SECONDS, stop_on_loss=STOP_ON_LOSS):
        self.max_daily_loss=float(max_daily_loss)
        self.max_concurrent=max(1,int(max_concurrent))
        self.cooldown_s=max(0,int(cooldown_s))
        self.stop_on_loss=bool(stop_on_loss)
        self.state=RiskState()

    def can_trade(self):
        if self.state.stopped:
            return False, f"auto-stop active: {self.state.stop_reason}"
        if self.state.active_orders >= self.max_concurrent:
            return False, f"max concurrent orders ({self.max_concurrent}) reached"
        remaining=self.cooldown_s-(time.time()-self.state.last_trade_ts)
        if self.state.last_trade_ts and remaining>0:
            return False, f"cooldown active ({int(remaining)}s left)"
        if self.stop_on_loss and self.state.daily_pnl <= -self.max_daily_loss:
            self.state.stopped=True
            self.state.stop_reason=f"daily loss cap hit ({self.state.daily_pnl:.0f})"
            return False,self.state.stop_reason
        return True,"ok"

    def on_trade_opened(self):
        self.state.active_orders+=1
        self.state.last_trade_ts=time.time()

    def on_trade_closed(self,pnl):
        self.state.active_orders=max(0,self.state.active_orders-1)
        self.state.trade_count+=1
        self.state.daily_pnl+=float(pnl)

    def force_stop(self,reason):
        self.state.stopped=True
        self.state.stop_reason=str(reason)
