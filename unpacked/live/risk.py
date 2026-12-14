"""Persistent daily risk gates for paper scanning; state is UTC-day scoped."""
from __future__ import annotations

import json
import os
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from config import MAX_DAILY_LOSS, MAX_CONCURRENT_ORDERS, COOLDOWN_SECONDS, STOP_ON_LOSS


def _utc_day() -> str:
    return datetime.now(timezone.utc).date().isoformat()


@contextmanager
def _process_lock(path: Path):
    """Cross-process advisory lock; the lock file is intentionally persistent."""
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


@dataclass
class RiskState:
    daily_pnl: float = 0.0
    trade_count: int = 0
    last_trade_ts: float = 0.0
    active_orders: int = 0
    stopped: bool = False
    stop_reason: str = ""
    day: str = ""


class RiskManager:
    def __init__(self, max_daily_loss=MAX_DAILY_LOSS,
                 max_concurrent=MAX_CONCURRENT_ORDERS,
                 cooldown_s=COOLDOWN_SECONDS, stop_on_loss=STOP_ON_LOSS,
                 state_path=None):
        self.max_daily_loss = float(max_daily_loss)
        if self.max_daily_loss <= 0:
            raise ValueError("max_daily_loss must be positive")
        self.max_concurrent = max(1, int(max_concurrent))
        self.cooldown_s = max(0, int(cooldown_s))
        self.stop_on_loss = bool(stop_on_loss)
        self.path = Path(state_path or os.getenv("RISK_STATE_PATH", "data/risk-state.json"))
        self.state = RiskState(day=_utc_day())
        with _process_lock(self.path):
            self._load()

    def _load(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.state = RiskState(day=_utc_day())
            return
        if not isinstance(raw, dict) or raw.get("mode") != "paper-risk":
            raise ValueError("Invalid persisted risk state")
        today = _utc_day()
        if raw.get("day") != today:
            self.state = RiskState(day=today)
            self._save()
            return
        try:
            daily_pnl = float(raw.get("daily_pnl", 0.0))
            trade_count = raw.get("trade_count", 0)
            active_orders = raw.get("active_orders", 0)
            last_trade_ts = float(raw.get("last_trade_ts", 0.0))
            stopped = raw.get("stopped", False)
            stop_reason = raw.get("stop_reason", "")
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("Invalid persisted risk state") from exc
        if (not __import__("math").isfinite(daily_pnl)
                or not __import__("math").isfinite(last_trade_ts) or last_trade_ts < 0
                or isinstance(trade_count, bool) or not isinstance(trade_count, int)
                or trade_count < 0 or isinstance(active_orders, bool)
                or not isinstance(active_orders, int) or active_orders < 0
                or not isinstance(stopped, bool)
                or not isinstance(stop_reason, str)
                or last_trade_ts > time.time() + 60):
            raise ValueError("Invalid persisted risk state")
        self.state = RiskState(
            daily_pnl=daily_pnl, trade_count=trade_count,
            last_trade_ts=last_trade_ts, active_orders=active_orders,
            stopped=stopped, stop_reason=stop_reason, day=today,
        )

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "mode": "paper-risk", "day": self.state.day or _utc_day(),
            "daily_pnl": self.state.daily_pnl, "trade_count": self.state.trade_count,
            "active_orders": self.state.active_orders,
            "last_trade_ts": self.state.last_trade_ts,
            "stopped": self.state.stopped, "stop_reason": self.state.stop_reason,
        }
        fd, tmp = tempfile.mkstemp(prefix=self.path.name, dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, sort_keys=True, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    @contextmanager
    def execution_guard(self):
        """Serialize a complete local paper execution across processes."""
        with _process_lock(self.path):
            self._load()
            if self.state.stopped:
                yield False, f"auto-stop active: {self.state.stop_reason}"
                return
            if self.stop_on_loss and self.state.daily_pnl <= -self.max_daily_loss:
                self.state.stopped = True
                self.state.stop_reason = f"daily loss cap hit ({self.state.daily_pnl:.4f} USDT)"
                self._save()
                yield False, self.state.stop_reason
                return
            remaining = self.cooldown_s - (time.time() - self.state.last_trade_ts)
            if self.state.last_trade_ts and remaining > 0:
                yield False, f"cooldown active ({int(remaining)}s left)"
                return
            yield True, "ok"

    def record_trade_locked(self, pnl):
        """Record a completed paper trade while execution_guard owns the process lock."""
        value = float(pnl)
        if not __import__("math").isfinite(value):
            raise ValueError("pnl must be finite")
        self.state.daily_pnl += value
        self.state.trade_count += 1
        self.state.last_trade_ts = time.time()
        if self.stop_on_loss and self.state.daily_pnl <= -self.max_daily_loss:
            self.state.stopped = True
            self.state.stop_reason = f"daily loss cap hit ({self.state.daily_pnl:.4f} USDT)"
        self._save()

    def can_trade(self):
        with _process_lock(self.path):
            self._load()
            if self.state.stopped:
                return False, f"auto-stop active: {self.state.stop_reason}"
            if self.state.active_orders >= self.max_concurrent:
                return False, f"max concurrent orders ({self.max_concurrent}) reached"
            remaining = self.cooldown_s - (time.time() - self.state.last_trade_ts)
            if self.state.last_trade_ts and remaining > 0:
                return False, f"cooldown active ({int(remaining)}s left)"
            if self.stop_on_loss and self.state.daily_pnl <= -self.max_daily_loss:
                self.state.stopped = True
                self.state.stop_reason = f"daily loss cap hit ({self.state.daily_pnl:.4f} USDT)"
                self._save()
                return False, self.state.stop_reason
            return True, "ok"

    def on_trade_opened(self):
        with _process_lock(self.path):
            self._load()
            if self.state.stopped:
                raise RuntimeError(f"risk stop active: {self.state.stop_reason}")
            if self.state.active_orders >= self.max_concurrent:
                raise RuntimeError(f"max concurrent orders ({self.max_concurrent}) reached")
            self.state.active_orders += 1
            self.state.last_trade_ts = time.time()
            self._save()

    def on_trade_closed(self, pnl):
        value = float(pnl)
        if not __import__("math").isfinite(value):
            raise ValueError("pnl must be finite")
        with _process_lock(self.path):
            self._load()
            self.state.active_orders = max(0, self.state.active_orders - 1)
            self.state.trade_count += 1
            self.state.daily_pnl += value
            if self.stop_on_loss and self.state.daily_pnl <= -self.max_daily_loss:
                self.state.stopped = True
                self.state.stop_reason = f"daily loss cap hit ({self.state.daily_pnl:.4f} USDT)"
            self._save()

    def force_stop(self, reason):
        with _process_lock(self.path):
            self._load()
            self.state.stopped = True
            self.state.stop_reason = str(reason)
            self._save()
