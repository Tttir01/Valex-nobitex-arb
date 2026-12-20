"""Three-leg indicative PAPER execution for single-exchange Toman triangles.

This module writes only to the local PaperLedger. It has no exchange client
imports and cannot submit, cancel, or amend real exchange orders.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
import time
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from config import (
    COOLDOWN_SECONDS, ENABLE_LIVE_TRADING, FEE_BUY, FEE_SELL,
    MAX_DAILY_LOSS_TOMAN, PAPER_MODE, SLIPPAGE_BPS,
)
from live.paper_ledger import PaperLedger
from live.single_exchange import _levels, _normalize_asset, _split_market


def _leg_fill(amount: float, source: str, target: str, market: str, book: dict,
              fee_buy: float, fee_sell: float, slippage_bps: float,
              fee_schedule: dict[str, tuple[float, float]] | None) -> tuple[dict, float] | None:
    """Return an indicative paper order and the net output asset amount."""
    source, target = _normalize_asset(source), _normalize_asset(target)
    pair = _split_market(market)
    if pair is None:
        return None
    base, quote = pair
    slip = slippage_bps / 10000.0
    if not all(math.isfinite(float(x)) for x in (amount, fee_buy, fee_sell, slippage_bps)):
        return None
    if amount <= 0 or fee_buy < 0 or fee_sell < 0 or fee_buy >= 1 or fee_sell >= 1 or not 0 <= slippage_bps < 10000:
        return None
    if fee_schedule is not None:
        rates = fee_schedule.get(quote)
        if not isinstance(rates, (tuple, list)) or len(rates) != 2:
            return None
        try:
            fee_buy, fee_sell = map(float, rates)
        except (TypeError, ValueError, OverflowError):
            return None
        if not all(math.isfinite(x) and 0 <= x < 1 for x in (fee_buy, fee_sell)):
            return None

    if source == quote and target == base:
        remaining, base_qty, quote_spent = amount, 0.0, 0.0
        for price, available in _levels(book, "asks"):
            take = min(available, remaining / price)
            if take <= 0:
                continue
            base_qty += take
            cost = take * price
            quote_spent += cost
            remaining -= cost
            if remaining <= max(1e-10, amount * 1e-10):
                break
        if remaining > max(1e-10, amount * 1e-10) or base_qty <= 0:
            return None
        avg = quote_spent / base_qty
        return ({"side": "buy", "quantity": base_qty, "price": avg,
                 "fee_rate": fee_buy, "fee_asset": base,
                 "fee_amount": base_qty * fee_buy},
                base_qty * (1.0 - fee_buy) * (1.0 - slip))

    if source == base and target == quote:
        remaining, base_sold, quote_received = amount, 0.0, 0.0
        for price, available in _levels(book, "bids"):
            take = min(available, remaining)
            if take <= 0:
                continue
            base_sold += take
            quote_received += take * price
            remaining -= take
            if remaining <= max(1e-12, amount * 1e-10):
                break
        if remaining > max(1e-12, amount * 1e-10) or base_sold <= 0:
            return None
        avg = quote_received / base_sold
        return ({"side": "sell", "quantity": base_sold, "price": avg,
                 "fee_rate": fee_sell, "fee_asset": quote,
                 "fee_amount": quote_received * fee_sell},
                quote_received * (1.0 - fee_sell) * (1.0 - slip))
    return None


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name, dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)



@contextmanager
def _risk_state_lock(path: Path):
    """Serialize the complete paper-risk read/check/update cycle across processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    with lock_path.open("a+b") as lock_file:
        if os.name == "nt":
            import msvcrt
            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\\0")
                lock_file.flush()
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

def simulate_triangle_paper(triangle: Any, books: dict[str, dict], *,
                            fee_buy: float = FEE_BUY, fee_sell: float = FEE_SELL,
                            slippage_bps: float = SLIPPAGE_BPS,
                            fee_schedule: dict[str, tuple[float, float]] | None = None,
                            execution_id: str | None = None) -> dict:
    """Record three indicative filled legs; never calls an exchange API."""
    if not PAPER_MODE or ENABLE_LIVE_TRADING:
        return {"executed": False, "error": "PAPER_LOCK_REQUIRED"}
    if len(getattr(triangle, "path", ())) != 4 or len(getattr(triangle, "markets", ())) != 3:
        return {"executed": False, "error": "INVALID_TRIANGLE_SHAPE"}
    if not math.isfinite(float(triangle.start_toman)) or triangle.start_toman <= 0:
        return {"executed": False, "error": "INVALID_START_CAPITAL"}

    amount = float(triangle.start_toman)
    legs = []
    for index, market in enumerate(triangle.markets):
        book = books.get(market)
        if not isinstance(book, dict):
            return {"executed": False, "error": f"MISSING_BOOK:{market}"}
        result = _leg_fill(amount, triangle.path[index], triangle.path[index + 1],
                           market, book, fee_buy, fee_sell, slippage_bps, fee_schedule)
        if result is None:
            return {"executed": False, "error": f"INSUFFICIENT_OR_INVALID_DEPTH:{market}"}
        order, amount = result
        legs.append({"market": market, **order})

    if not math.isfinite(amount) or amount <= 0:
        return {"executed": False, "error": "INVALID_FINAL_AMOUNT"}
    expected = float(triangle.final_toman)
    if not math.isfinite(expected) or abs(amount - expected) > max(1e-7, abs(expected) * 1e-8):
        return {"executed": False, "error": "PAPER_REPLAY_MISMATCH"}

    namespace = execution_id or str(int(time.time()))
    identity = "|".join((str(triangle.exchange).lower(), *triangle.path,
                         *triangle.markets, f"{triangle.start_toman:.8f}", namespace))
    tag = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
    client_ids = [f"{tag}-leg-{i}" for i in range(1, 4)]

    # The deployed autonomous workflow requires the durable PostgreSQL journal.
    # Local JSON remains available only for isolated/offline regression tests.
    if os.getenv("TRIANGLE_PAPER_DB_REQUIRED", "").strip().lower() == "true":
        from live.triangle_paper_store_postgres import PostgresTrianglePaperStore
        durable = PostgresTrianglePaperStore().record_triangle(
            execution_id=tag, exchange=str(triangle.exchange).lower(), legs=legs,
            start_toman=float(triangle.start_toman), final_toman=amount,
            max_daily_loss=float(MAX_DAILY_LOSS_TOMAN),
            cooldown_seconds=int(COOLDOWN_SECONDS),
        )
        if durable.get("executed"):
            durable.update({
                "path": list(triangle.path),
                "start_toman": float(triangle.start_toman),
                "final_toman": amount,
                "legs": legs,
            })
        return durable

    ledger = PaperLedger(os.getenv("TRIANGLE_PAPER_LEDGER_PATH", "data/triangle-paper-orders.json"))
    risk_path = Path(os.getenv("TRIANGLE_PAPER_RISK_STATE_PATH", "data/triangle-paper-risk.json"))
    with _risk_state_lock(risk_path):
        # Read the ledger only after acquiring the cross-process risk lock.
        # Otherwise a caller waiting behind another execution can act on a
        # stale pre-lock snapshot and misreport a completed execution as new.
        prior = {item.client_order_id for item in ledger.list_orders()}
        existing_legs = sum(item in prior for item in client_ids)
        duplicate = existing_legs == len(client_ids)
        recovering = 0 < existing_legs < len(client_ids)
        risk_path = Path(os.getenv("TRIANGLE_PAPER_RISK_STATE_PATH", "data/triangle-paper-risk.json"))
        try:
            risk = json.loads(risk_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            risk = None
        if risk is not None:
            if not isinstance(risk, dict) or risk.get("mode") != "triangle-paper-risk":
                raise ValueError("invalid triangle paper risk state")
            try:
                risk_day = datetime.strptime(risk["day"], "%Y-%m-%d").date()
                daily = float(risk["daily_pnl_toman"])
                trade_count = risk["trade_count"]
                last = float(risk["last_trade_ts"])
                recorded_ids = risk["recorded_execution_ids"]
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise ValueError("invalid triangle paper risk state") from exc
            if (not math.isfinite(daily) or not math.isfinite(last) or last < 0
                    or isinstance(trade_count, bool) or not isinstance(trade_count, int)
                    or trade_count < 0 or not isinstance(recorded_ids, list)
                    or any(not isinstance(item, str) or not item for item in recorded_ids)
                    or len(recorded_ids) != len(set(recorded_ids))):
                raise ValueError("invalid triangle paper risk state")
            if last > time.time() + 60:
                raise ValueError("invalid future triangle paper risk timestamp")
            risk = {"mode": "triangle-paper-risk", "day": risk_day.isoformat(),
                    "daily_pnl_toman": daily, "trade_count": trade_count,
                    "last_trade_ts": last, "recorded_execution_ids": recorded_ids}
        else:
            risk = {"mode": "triangle-paper-risk", "day": "",
                    "daily_pnl_toman": 0.0, "trade_count": 0,
                    "last_trade_ts": 0.0, "recorded_execution_ids": []}
    
        today = datetime.now(timezone.utc).date().isoformat()
        if risk.get("day") != today:
            risk = {"mode": "triangle-paper-risk", "day": today,
                    "daily_pnl_toman": 0.0, "trade_count": 0,
                    "last_trade_ts": 0.0, "recorded_execution_ids": []}
        # An interrupted three-leg paper cycle must be completed before new
        # risk gates are applied; it does not create a second independent trade.
        if not duplicate and not recovering:
            daily = risk["daily_pnl_toman"]
            if daily <= -float(MAX_DAILY_LOSS_TOMAN):
                return {"executed": False, "error": "TRIANGLE_PAPER_DAILY_LOSS_LIMIT"}
            projected_pnl = amount - float(triangle.start_toman)
            projected_daily = daily + projected_pnl
            if projected_daily <= -float(MAX_DAILY_LOSS_TOMAN):
                return {
                    "executed": False,
                    "error": "TRIANGLE_PAPER_PROJECTED_DAILY_LOSS_LIMIT",
                    "projected_daily_pnl_toman": projected_daily,
                }
            last = risk["last_trade_ts"]
            remaining = float(COOLDOWN_SECONDS) - (time.time() - last)
            if last and remaining > 0:
                return {"executed": False, "error": f"TRIANGLE_PAPER_COOLDOWN:{int(remaining)}s"}
    
        created = []
        for i, leg in enumerate(legs):
            order = ledger.create_order(
                client_order_id=client_ids[i], symbol=leg["market"],
                exchange=triangle.exchange, side=leg["side"],
                quantity=leg["quantity"], limit_price=leg["price"],
            )
            if order.status in ("open", "partially_filled"):
                ledger.apply_fill(order.order_id, order.quantity - order.filled_quantity, leg["price"])
            created.append(ledger.get_order(order.order_id))
        reconciliation = ledger.reconcile()
        if not reconciliation["ok"] or any(order.status != "filled" for order in created):
            return {"executed": False, "paper": True, "error": "TRIANGLE_PAPER_RECONCILIATION_FAILED",
                    "reconciliation": reconciliation}
    
        pnl = amount - float(triangle.start_toman)
        recorded = set(risk.get("recorded_execution_ids", []))
        if tag not in recorded:
            risk["daily_pnl_toman"] = float(risk.get("daily_pnl_toman", 0.0)) + pnl
            risk["trade_count"] = int(risk.get("trade_count", 0)) + 1
            risk["last_trade_ts"] = time.time()
            recorded.add(tag)
            risk["recorded_execution_ids"] = sorted(recorded)
            _atomic_json(risk_path, risk)
    
        return {
            "executed": True, "paper": True, "duplicate": duplicate,
            "exchange": triangle.exchange, "path": list(triangle.path),
            "start_toman": float(triangle.start_toman), "final_toman": amount,
            "paper_pnl_toman": pnl, "legs": legs,
            "order_ids": [order.order_id for order in created],
            "trade_count": int(risk.get("trade_count", 0)),
            "daily_pnl_toman": float(risk.get("daily_pnl_toman", 0.0)),
            "reconciliation": reconciliation,
            "message": "THREE-LEG PAPER SIMULATION ONLY; indicative order-book VWAP fills; no exchange order sent.",
        }
    