"""PostgreSQL-backed durable order journal for hosted runners.

Uses the private schema provisioned in Supabase. This store records order intents
and read-only snapshots only; it never submits, cancels, or retries exchange orders.
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from typing import Any

from live.order_recovery import decide_order_recovery


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PostgresExchangeOrderStore:
    """Durable PostgreSQL journal with one-shot submission markers."""

    def __init__(self, dsn: str | None = None):
        self.dsn = (dsn or os.getenv("SUPABASE_DB_URL", "")).strip()
        if not self.dsn:
            raise ValueError("SUPABASE_DB_URL is required for PostgreSQL order journal")
        self._initialize()

    def _connect(self):
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError("POSTGRES_DRIVER_MISSING: install project requirements") from exc
        return psycopg.connect(
            self.dsn, connect_timeout=10, sslmode="require", row_factory=dict_row
        )

    def _initialize(self) -> None:
        # Schema is provisioned by the versioned Supabase migration. Never create
        # production tables implicitly from a scanner process.
        with self._connect() as db:
            row = db.execute(
                """select count(*)::int as n from information_schema.tables
                   where table_schema='private'
                     and table_name in ('exchange_orders','exchange_order_events')"""
            ).fetchone()
            if not row or row["n"] != 2:
                raise RuntimeError("SUPABASE_ORDER_JOURNAL_SCHEMA_MISSING")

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

    @staticmethod
    def _event(db, exchange: str, client_order_id: str,
               event_type: str, event: dict, now: str) -> None:
        from psycopg.types.json import Jsonb
        db.execute(
            """insert into private.exchange_order_events
               (exchange,client_order_id,event_type,event_json,created_at)
               values (%s,%s,%s,%s,%s)""",
            (exchange, client_order_id, event_type, Jsonb(event), now),
        )

    def register_intent(self, *, exchange: str, client_order_id: str, symbol: str,
                        side: str, quantity: float, limit_price: float) -> dict:
        venue, cid, sym, direction, qty, price = self._validate_intent(
            exchange, client_order_id, symbol, side, quantity, limit_price
        )
        now = _utc_now()
        with self._connect() as db:
            inserted = db.execute(
                """insert into private.exchange_orders
                   (exchange,client_order_id,symbol,side,expected_quantity,limit_price,
                    filled_quantity,remaining_quantity,state,decision,last_reason,created_at,updated_at)
                   values (%s,%s,%s,%s,%s,%s,0,%s,'intent_recorded',
                    'submission_not_authorized','intent_persisted_before_any_submission',%s,%s)
                   on conflict (exchange,client_order_id) do nothing
                   returning *""",
                (venue, cid, sym, direction, qty, price, qty, now, now),
            ).fetchone()
            created = inserted is not None
            row = inserted or db.execute(
                """select * from private.exchange_orders
                   where exchange=%s and client_order_id=%s for update""",
                (venue, cid),
            ).fetchone()
            if not row:
                raise RuntimeError("ORDER_INTENT_PERSIST_FAILED")
            expected = (row["symbol"], row["side"], float(row["expected_quantity"]), float(row["limit_price"]))
            supplied = (sym, direction, qty, price)
            if expected != supplied:
                raise ValueError("client_order_id already exists with different intent")
            if created:
                self._event(db, venue, cid, "intent_registered", {
                    "symbol": sym, "side": direction, "expected_quantity": qty,
                    "limit_price": price, "state": "intent_recorded",
                }, now)
            return dict(row)

    def begin_submission(self, *, exchange: str, client_order_id: str) -> dict:
        venue, cid = str(exchange).strip().lower(), str(client_order_id).strip()
        if venue not in ("wallex", "nobitex") or not cid:
            raise ValueError("valid exchange and client_order_id are required")
        now = _utc_now()
        with self._connect() as db:
            row = db.execute(
                """update private.exchange_orders
                   set state='submission_attempted',
                       decision='submission_outcome_must_be_reconciled',
                       last_reason='durable_submission_marker_written_before_network_call',
                       updated_at=%s
                   where exchange=%s and client_order_id=%s and state='intent_recorded'
                   returning *""",
                (now, venue, cid),
            ).fetchone()
            if not row:
                raise RuntimeError(
                    "DUPLICATE_SUBMISSION_BLOCKED: intent missing or already consumed"
                )
            self._event(db, venue, cid, "submission_attempted", {
                "state": "submission_attempted", "retry_allowed": False,
                "note": "marker persisted before network call; reconcile before any further action",
            }, now)
            return dict(row)

    def record_snapshot(self, *, exchange: str, client_order_id: str,
                        response: dict, exchange_order_id: str | int | None = None) -> dict:
        venue, cid = str(exchange).strip().lower(), str(client_order_id).strip()
        now = _utc_now()
        with self._connect() as db:
            row = db.execute(
                """select * from private.exchange_orders
                   where exchange=%s and client_order_id=%s for update""",
                (venue, cid),
            ).fetchone()
            if not row:
                raise KeyError("exchange order intent not found")
            decision = decide_order_recovery(venue, response, float(row["expected_quantity"]))
            state = decision.get("state") or {}
            new_filled = float(decision.get("filled_quantity", row["filled_quantity"]))
            tolerance = max(1e-12, float(row["expected_quantity"]) * 1e-9)
            if new_filled < float(row["filled_quantity"]) - tolerance:
                decision = {"decision": "quarantine", "reason": "exchange_fill_regressed",
                            "retry_allowed": False}
                new_filled = float(row["filled_quantity"])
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
            snapshot_order = state.get("raw") if isinstance(state.get("raw"), dict) else {}
            discovered_id = snapshot_order.get("id") or snapshot_order.get("clientOrderId")
            new_exchange_id = (
                str(exchange_order_id) if exchange_order_id is not None
                else str(discovered_id) if discovered_id is not None
                else row["exchange_order_id"]
            )
            remaining = max(0.0, float(row["expected_quantity"]) - new_filled)
            safe_snapshot = {
                "normalized_status": state.get("status"), "raw_status": state.get("raw_status"),
                "original_quantity": state.get("original_quantity"),
                "filled_quantity": new_filled, "remaining_quantity": remaining,
                "average_fill_price": state.get("average_fill_price"), "fee": state.get("fee"),
                "decision": decision["decision"], "reason": decision["reason"],
                "retry_allowed": False,
            }
            updated = db.execute(
                """update private.exchange_orders set exchange_order_id=%s,
                   filled_quantity=%s,remaining_quantity=%s,average_fill_price=%s,fee=%s,
                   state=%s,decision=%s,last_reason=%s,updated_at=%s
                   where exchange=%s and client_order_id=%s returning *""",
                (new_exchange_id, new_filled, remaining, state.get("average_fill_price"),
                 state.get("fee"), new_state, decision["decision"], decision["reason"],
                 now, venue, cid),
            ).fetchone()
            self._event(db, venue, cid, "exchange_snapshot", safe_snapshot, now)
            return dict(updated)

    def mark_lookup_failed(self, *, exchange: str, client_order_id: str,
                           error_type: str) -> dict:
        venue, cid = str(exchange).strip().lower(), str(client_order_id).strip()
        now = _utc_now()
        reason = "status_lookup_failed:" + "".join(
            ch for ch in str(error_type) if ch.isalnum() or ch in "._-"
        )[:80]
        with self._connect() as db:
            row = db.execute(
                """update private.exchange_orders
                   set state=case when state in ('filled','canceled') then state else 'quarantined' end,
                       decision=case when state in ('filled','canceled') then decision else 'quarantine' end,
                       last_reason=%s,updated_at=%s
                   where exchange=%s and client_order_id=%s returning *""",
                (reason, now, venue, cid),
            ).fetchone()
            if not row:
                raise KeyError("exchange order intent not found")
            self._event(db, venue, cid, "status_lookup_failed",
                        {"reason": reason, "retry_allowed": False}, now)
            return dict(row)

    def get_order(self, *, exchange: str, client_order_id: str) -> dict | None:
        with self._connect() as db:
            row = db.execute(
                """select * from private.exchange_orders
                   where exchange=%s and client_order_id=%s""",
                (str(exchange).strip().lower(), str(client_order_id).strip()),
            ).fetchone()
            return dict(row) if row else None

    def list_unresolved(self) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                """select * from private.exchange_orders
                   where state not in ('filled','canceled')
                   order by created_at,exchange,client_order_id"""
            ).fetchall()
            return [dict(row) for row in rows]

    def events(self, *, exchange: str, client_order_id: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                """select event_id,event_type,event_json,created_at
                   from private.exchange_order_events
                   where exchange=%s and client_order_id=%s order by event_id""",
                (str(exchange).strip().lower(), str(client_order_id).strip()),
            ).fetchall()
            return [{**dict(row), "event": row["event_json"]} for row in rows]

    def integrity_check(self) -> dict:
        with self._connect() as db:
            row = db.execute(
                """select count(*)::int as invalid from private.exchange_orders
                   where expected_quantity<=0 or filled_quantity<0
                      or filled_quantity>expected_quantity+1e-9 or remaining_quantity<0"""
            ).fetchone()
            invalid = int(row["invalid"])
            return {"ok": invalid == 0, "database": "postgresql",
                    "invalid_order_rows": invalid}


# Keep recovery orchestration shared with the SQLite implementation.
from live.exchange_order_store import reconcile_unresolved_orders, reconcile_order_by_client_id
