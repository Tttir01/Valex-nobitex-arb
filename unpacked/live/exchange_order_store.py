"""Persistent SQLite journal for exchange-order intent and reconciliation.

This store is separate from the paper ledger. It records only explicitly supplied
order intents and read-only exchange snapshots; it never submits or cancels orders.
Unknown states and lookup failures are quarantined and cannot authorize retries.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from live.order_recovery import decide_order_recovery


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ExchangeOrderStore:
    """Durable, append-only event journal with conservative current-state projection."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA busy_timeout=15000")
            if self.path != ":memory:":
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()

    def _initialize(self):
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS exchange_orders (
                    exchange TEXT NOT NULL,
                    client_order_id TEXT NOT NULL,
                    exchange_order_id TEXT,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    expected_quantity REAL NOT NULL,
                    limit_price REAL NOT NULL,
                    filled_quantity REAL NOT NULL DEFAULT 0,
                    remaining_quantity REAL NOT NULL,
                    average_fill_price REAL,
                    fee REAL,
                    state TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    last_reason TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (exchange, client_order_id)
                );
                CREATE UNIQUE INDEX IF NOT EXISTS ux_exchange_order_id
                    ON exchange_orders(exchange, exchange_order_id)
                    WHERE exchange_order_id IS NOT NULL;
                CREATE TABLE IF NOT EXISTS exchange_order_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    exchange TEXT NOT NULL,
                    client_order_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    event_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(exchange, client_order_id)
                        REFERENCES exchange_orders(exchange, client_order_id)
                );
                CREATE INDEX IF NOT EXISTS ix_exchange_order_events
                    ON exchange_order_events(exchange, client_order_id, event_id);
            """)

    @staticmethod
    def _validate_intent(exchange: str, client_order_id: str, symbol: str,
                         side: str, quantity: float, limit_price: float):
        venue = str(exchange).strip().lower()
        cid = str(client_order_id).strip()
        sym = str(symbol).strip().upper()
        direction = str(side).strip().lower()
        try:
            qty, price = float(quantity), float(limit_price)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("quantity and limit_price must be finite positive numbers") from None
        if venue not in ("wallex", "nobitex") or not cid or not sym:
            raise ValueError("valid exchange, client_order_id and symbol are required")
        if direction not in ("buy", "sell"):
            raise ValueError("side must be buy or sell")
        if not math.isfinite(qty) or not math.isfinite(price) or qty <= 0 or price <= 0:
            raise ValueError("quantity and limit_price must be finite positive numbers")
        return venue, cid, sym, direction, qty, price

    def register_intent(self, *, exchange: str, client_order_id: str, symbol: str,
                        side: str, quantity: float, limit_price: float) -> dict:
        """Persist intent before any future order submission; idempotent on exact match."""
        venue, cid, sym, direction, qty, price = self._validate_intent(
            exchange, client_order_id, symbol, side, quantity, limit_price
        )
        now = _utc_now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM exchange_orders WHERE exchange=? AND client_order_id=?",
                (venue, cid),
            ).fetchone()
            if row:
                expected = (row["symbol"], row["side"], row["expected_quantity"], row["limit_price"])
                supplied = (sym, direction, qty, price)
                if expected != supplied:
                    db.rollback()
                    raise ValueError("client_order_id already exists with different intent")
                db.commit()
                return dict(row)
            db.execute("""
                INSERT INTO exchange_orders(
                    exchange, client_order_id, symbol, side, expected_quantity,
                    limit_price, filled_quantity, remaining_quantity, state,
                    decision, last_reason, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,0,?,'intent_recorded','submission_not_authorized',
                         'intent_persisted_before_any_submission',?,?)
            """, (venue, cid, sym, direction, qty, price, qty, now, now))
            event = {"symbol": sym, "side": direction, "expected_quantity": qty,
                     "limit_price": price, "state": "intent_recorded"}
            db.execute("""
                INSERT INTO exchange_order_events(exchange,client_order_id,event_type,event_json,created_at)
                VALUES(?,?, 'intent_registered', ?, ?)
            """, (venue, cid, json.dumps(event, sort_keys=True), now))
            db.commit()
            return dict(db.execute(
                "SELECT * FROM exchange_orders WHERE exchange=? AND client_order_id=?",
                (venue, cid),
            ).fetchone())

    def begin_submission(self, *, exchange: str, client_order_id: str) -> dict:
        """Durably consume an order intent before a network submission is attempted.

        This is a one-way gate: the same client ID can never be authorized twice.
        If the process crashes or the response times out after this commit, the
        intent remains unresolved and must be reconciled by read-only status lookup.
        This method itself never contacts an exchange.
        """
        venue, cid = str(exchange).strip().lower(), str(client_order_id).strip()
        if venue not in ("wallex", "nobitex") or not cid:
            raise ValueError("valid exchange and client_order_id are required")
        now = _utc_now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM exchange_orders WHERE exchange=? AND client_order_id=?",
                (venue, cid),
            ).fetchone()
            if not row:
                db.rollback()
                raise KeyError("exchange order intent not found")
            if row["state"] != "intent_recorded":
                db.rollback()
                raise RuntimeError(
                    "DUPLICATE_SUBMISSION_BLOCKED: intent is not in the pristine state"
                )
            db.execute("""
                UPDATE exchange_orders SET state='submission_attempted',
                    decision='submission_outcome_must_be_reconciled',
                    last_reason='durable_submission_marker_written_before_network_call',
                    updated_at=?
                WHERE exchange=? AND client_order_id=? AND state='intent_recorded'
            """, (now, venue, cid))
            if db.total_changes < 1:
                db.rollback()
                raise RuntimeError("DUPLICATE_SUBMISSION_BLOCKED: intent already consumed")
            event = {
                "state": "submission_attempted",
                "retry_allowed": False,
                "note": "marker persisted before network call; reconcile before any further action",
            }
            db.execute("""
                INSERT INTO exchange_order_events(exchange,client_order_id,event_type,event_json,created_at)
                VALUES(?,?,?,?,?)
            """, (venue, cid, "submission_attempted",
                  json.dumps(event, sort_keys=True), now))
            db.commit()
            return dict(db.execute(
                "SELECT * FROM exchange_orders WHERE exchange=? AND client_order_id=?",
                (venue, cid),
            ).fetchone())

    def record_snapshot(self, *, exchange: str, client_order_id: str,
                        response: dict, exchange_order_id: str | int | None = None) -> dict:
        """Persist a normalized read-only snapshot; never treats it as retry permission."""
        venue, cid = str(exchange).strip().lower(), str(client_order_id).strip()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM exchange_orders WHERE exchange=? AND client_order_id=?",
                (venue, cid),
            ).fetchone()
            if not row:
                db.rollback()
                raise KeyError("exchange order intent not found")
            decision = decide_order_recovery(venue, response, row["expected_quantity"])
            state = decision.get("state") or {}
            new_filled = decision.get("filled_quantity", row["filled_quantity"])
            if new_filled < row["filled_quantity"] - max(1e-12, row["expected_quantity"] * 1e-9):
                decision = {"decision": "quarantine", "reason": "exchange_fill_regressed",
                            "retry_allowed": False}
                new_filled = row["filled_quantity"]
            snapshot_order = state.get("raw") if isinstance(state.get("raw"), dict) else {}
            discovered_id = snapshot_order.get("id") or snapshot_order.get("clientOrderId")
            new_exchange_id = (
                str(exchange_order_id) if exchange_order_id is not None
                else str(discovered_id) if discovered_id is not None
                else row["exchange_order_id"]
            )
            if decision["decision"] == "quarantine":
                new_state = "quarantined"
            elif decision["decision"] == "record_filled":
                new_state = "filled"
            elif decision["decision"] == "record_canceled":
                new_state = "canceled"
            elif decision["decision"] == "preserve_partial_review_remainder":
                new_state = "partially_filled"
            elif decision["decision"] == "wait_or_cancel_by_separate_policy":
                new_state = "open"
            else:
                new_state = "quarantined"
            if row["state"] in ("filled", "canceled") and new_state != row["state"]:
                new_state = "quarantined"
                decision = {"decision": "quarantine", "reason": "terminal_order_state_changed",
                            "retry_allowed": False}
            now = _utc_now()
            safe_snapshot = {
                "normalized_status": state.get("status"),
                "raw_status": state.get("raw_status"),
                "original_quantity": state.get("original_quantity"),
                "filled_quantity": new_filled,
                "remaining_quantity": max(0.0, row["expected_quantity"] - new_filled),
                "average_fill_price": state.get("average_fill_price"),
                "fee": state.get("fee"),
                "decision": decision["decision"],
                "reason": decision["reason"],
                "retry_allowed": False,
            }
            db.execute("""
                UPDATE exchange_orders SET exchange_order_id=?, filled_quantity=?,
                    remaining_quantity=?, average_fill_price=?, fee=?, state=?,
                    decision=?, last_reason=?, updated_at=?
                WHERE exchange=? AND client_order_id=?
            """, (
                new_exchange_id, new_filled,
                max(0.0, row["expected_quantity"] - new_filled),
                state.get("average_fill_price"), state.get("fee"), new_state,
                decision["decision"], decision["reason"], now, venue, cid,
            ))
            db.execute("""
                INSERT INTO exchange_order_events(exchange,client_order_id,event_type,event_json,created_at)
                VALUES(?,?,?,?,?)
            """, (venue, cid, "exchange_snapshot", json.dumps(safe_snapshot, sort_keys=True), now))
            db.commit()
            return dict(db.execute(
                "SELECT * FROM exchange_orders WHERE exchange=? AND client_order_id=?",
                (venue, cid),
            ).fetchone())

    def mark_lookup_failed(self, *, exchange: str, client_order_id: str,
                           error_type: str) -> dict:
        """Quarantine a record when a status lookup times out or cannot be trusted."""
        venue, cid = str(exchange).strip().lower(), str(client_order_id).strip()
        now = _utc_now()
        reason = "status_lookup_failed:" + "".join(
            ch for ch in str(error_type) if ch.isalnum() or ch in "._-"
        )[:80]
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM exchange_orders WHERE exchange=? AND client_order_id=?",
                (venue, cid),
            ).fetchone()
            if not row:
                db.rollback()
                raise KeyError("exchange order intent not found")
            if row["state"] not in ("filled", "canceled"):
                db.execute("""
                    UPDATE exchange_orders SET state='quarantined',
                        decision='quarantine', last_reason=?, updated_at=?
                    WHERE exchange=? AND client_order_id=?
                """, (reason, now, venue, cid))
            db.execute("""
                INSERT INTO exchange_order_events(exchange,client_order_id,event_type,event_json,created_at)
                VALUES(?,?,?,?,?)
            """, (venue, cid, "status_lookup_failed",
                  json.dumps({"reason": reason, "retry_allowed": False}, sort_keys=True), now))
            db.commit()
            return dict(db.execute(
                "SELECT * FROM exchange_orders WHERE exchange=? AND client_order_id=?",
                (venue, cid),
            ).fetchone())

    def get_order(self, *, exchange: str, client_order_id: str) -> dict | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM exchange_orders WHERE exchange=? AND client_order_id=?",
                (str(exchange).strip().lower(), str(client_order_id).strip()),
            ).fetchone()
            return dict(row) if row else None

    def list_unresolved(self) -> list[dict]:
        """Return all intents that are not conclusively filled or canceled."""
        with self._connect() as db:
            rows = db.execute("""
                SELECT * FROM exchange_orders
                WHERE state NOT IN ('filled','canceled')
                ORDER BY created_at, exchange, client_order_id
            """).fetchall()
            return [dict(row) for row in rows]

    def events(self, *, exchange: str, client_order_id: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute("""
                SELECT event_id,event_type,event_json,created_at
                FROM exchange_order_events
                WHERE exchange=? AND client_order_id=? ORDER BY event_id
            """, (str(exchange).strip().lower(), str(client_order_id).strip())).fetchall()
            return [{**dict(row), "event": json.loads(row["event_json"])} for row in rows]

    def integrity_check(self) -> dict:
        with self._connect() as db:
            result = db.execute("PRAGMA integrity_check").fetchone()[0]
            bad = db.execute("""
                SELECT COUNT(*) FROM exchange_orders
                WHERE expected_quantity<=0 OR filled_quantity<0
                   OR filled_quantity>expected_quantity+1e-9
                   OR remaining_quantity<0
            """).fetchone()[0]
            return {"ok": result == "ok" and bad == 0,
                    "sqlite": result, "invalid_order_rows": bad}


def reconcile_unresolved_orders(store: ExchangeOrderStore, wallex_api, nobitex_api) -> dict:
    """Read-only startup recovery for every durable unresolved order intent.

    This deliberately performs status lookups only. It does not place, cancel,
    or retry orders. Each result is committed to the SQLite journal before the
    next order is examined, so a process restart can resume from durable state.
    """
    results = []
    for record in store.list_unresolved():
        venue = record["exchange"]
        api = wallex_api if venue == "wallex" else nobitex_api
        result = reconcile_order_by_client_id(
            store, api, venue, record["client_order_id"]
        )
        results.append({
            "exchange": venue,
            "client_order_id": record["client_order_id"],
            "lookup": result.get("lookup"),
            "state": result.get("record", {}).get("state"),
            "decision": result.get("record", {}).get("decision"),
            "retry_allowed": False,
        })
    remaining = store.list_unresolved()
    integrity = store.integrity_check()
    return {
        "checked": len(results),
        "results": results,
        "unresolved_remaining": len(remaining),
        "integrity": integrity,
        "safe_to_submit": False,
        "message": "READ_ONLY_RECOVERY_ONLY: no order submission, cancellation, or retry was performed.",
    }



def reconcile_order_by_client_id(store: ExchangeOrderStore, account_api,
                                 exchange: str, client_order_id: str) -> dict:
    """Fetch one known order through read-only account APIs and persist its snapshot.

    Nobitex prefers the numeric exchange order ID when already known. Its
    clientOrderId lookup is used only as a fallback and remains subject to the
    exchange's documented experimental limitations. Lookup failures quarantine
    the intent; this function never submits, cancels, or retries.
    """
    venue = str(exchange).strip().lower()
    record = store.get_order(exchange=venue, client_order_id=client_order_id)
    if record is None:
        raise KeyError("exchange order intent not found")
    if record["state"] in ("filled", "canceled"):
        return {"record": record, "lookup": "skipped_terminal",
                "retry_allowed": False}
    try:
        if venue == "wallex":
            response = account_api.order_status(client_order_id)
        elif venue == "nobitex":
            raw_id = record.get("exchange_order_id")
            numeric_id = int(raw_id) if raw_id is not None and str(raw_id).isdigit() else None
            if numeric_id is not None:
                response = account_api.order_status(order_id=numeric_id)
            else:
                response = account_api.order_status(client_order_id=client_order_id)
        else:
            raise ValueError("exchange must be wallex or nobitex")
        updated = store.record_snapshot(
            exchange=venue, client_order_id=client_order_id, response=response,
            exchange_order_id=record.get("exchange_order_id"),
        )
        return {"record": updated, "lookup": "success", "retry_allowed": False}
    except Exception as exc:
        updated = store.mark_lookup_failed(
            exchange=venue, client_order_id=client_order_id,
            error_type=type(exc).__name__,
        )
        return {"record": updated, "lookup": "failed",
                "reason": updated["last_reason"], "retry_allowed": False}
