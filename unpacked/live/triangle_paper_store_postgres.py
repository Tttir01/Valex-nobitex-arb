"""Atomic Supabase-backed three-leg Toman triangle PAPER journal.

This module persists simulated fills only. It never imports or calls exchange
order endpoints. All three legs and the shared daily-risk update commit or roll
back in one PostgreSQL transaction.
"""
from __future__ import annotations

import math
import os
from datetime import datetime, timezone
from typing import Any


class PostgresTrianglePaperStore:
    def __init__(self, dsn: str | None = None):
        self.dsn = (dsn or os.getenv("SUPABASE_DB_URL", "")).strip()
        if not self.dsn:
            raise ValueError("SUPABASE_DB_URL is required for persistent triangle PAPER")
        try:
            import psycopg  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("POSTGRES_DRIVER_MISSING") from exc

    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(
            self.dsn, connect_timeout=10, sslmode="require", row_factory=dict_row
        )

    def record_triangle(
        self, *, execution_id: str, exchange: str, legs: list[dict[str, Any]],
        start_toman: float, final_toman: float, max_daily_loss: float,
        cooldown_seconds: int,
    ) -> dict[str, Any]:
        exchange = str(exchange).strip().lower()
        if not execution_id or exchange not in ("wallex", "nobitex"):
            raise ValueError("invalid triangle execution identity or exchange")
        if len(legs) != 3:
            raise ValueError("triangle PAPER execution must contain exactly three legs")
        values = (start_toman, final_toman, max_daily_loss)
        if not all(math.isfinite(float(value)) for value in values):
            raise ValueError("triangle PAPER totals must be finite")
        if float(start_toman) <= 0 or float(final_toman) <= 0:
            raise ValueError("triangle PAPER capital must be positive")

        normalized: list[dict[str, Any]] = []
        for index, raw in enumerate(legs, start=1):
            try:
                symbol = str(raw["market"]).strip().upper()
                side = str(raw["side"]).strip().lower()
                quantity = float(raw["quantity"])
                price = float(raw["price"])
                fee_rate = float(raw.get("fee_rate", 0.0))
                fee_amount = float(raw.get("fee_amount", 0.0))
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise ValueError("invalid triangle PAPER leg") from exc
            if (not symbol or side not in ("buy", "sell")
                    or not all(math.isfinite(x) for x in
                               (quantity, price, fee_rate, fee_amount))
                    or quantity <= 0 or price <= 0 or fee_rate < 0 or fee_amount < 0):
                raise ValueError("invalid triangle PAPER leg values")
            normalized.append({
                "leg_index": index, "market": symbol, "side": side,
                "quantity": quantity, "price": price, "fee_rate": fee_rate,
                "fee_amount": fee_amount, "fee_asset": str(raw.get("fee_asset", "")),
            })

        from psycopg.types.json import Jsonb

        now = datetime.now(timezone.utc)
        today = now.date()
        pnl = float(final_toman) - float(start_toman)
        client_ids = [f"{execution_id}-leg-{index}" for index in (1, 2, 3)]
        common_metadata = {
            "mode": "paper", "execution_id": execution_id,
            "paper_kind": "single_exchange_triangle", "exchange": exchange,
            "start_toman": float(start_toman), "final_toman": float(final_toman),
            "net_pnl_toman": pnl,
        }

        with self._connect() as db:
            # Use the same lock as cross-exchange PAPER so daily loss and cooldown
            # decisions are serialized across both execution types.
            db.execute("select pg_advisory_xact_lock(hashtext('arbix:fiat-paper-risk'))")
            db.execute(
                """insert into private.paper_risk_state
                   (state_key,day,daily_pnl_toman,trade_count,last_trade_ts,recorded_execution_ids)
                   values ('fiat-toman',%s,0,0,null,'{}'::text[])
                   on conflict (state_key) do nothing""", (today,)
            )
            risk = db.execute(
                "select * from private.paper_risk_state where state_key='fiat-toman' for update"
            ).fetchone()
            if not risk:
                raise RuntimeError("PAPER_RISK_STATE_UNAVAILABLE")

            existing = db.execute(
                """select leg_index,status from private.paper_triangle_legs
                   where execution_id=%s order by leg_index""", (execution_id,)
            ).fetchall()
            if existing:
                if (len(existing) != 3
                        or [int(row["leg_index"]) for row in existing] != [1, 2, 3]
                        or any(str(row["status"]).lower() != "filled" for row in existing)):
                    raise RuntimeError("PAPER_TRIANGLE_INCOMPLETE_QUARANTINED")
                if (risk["day"] == today
                        and execution_id not in list(risk["recorded_execution_ids"] or [])):
                    raise RuntimeError("PAPER_TRIANGLE_RISK_LEDGER_MISMATCH")
                daily = float(risk["daily_pnl_toman"]) if risk["day"] == today else 0.0
                count = int(risk["trade_count"]) if risk["day"] == today else 0
                db.execute(
                    """insert into private.paper_triangle_execution_events
                       (execution_id,event_type,event_data)
                       values (%s,'paper_triangle_replayed',%s)""",
                    (execution_id, Jsonb({"duplicate": True, **common_metadata}))
                )
                return {
                    "executed": True, "paper": True, "duplicate": True,
                    "exchange": exchange, "paper_pnl_toman": pnl,
                    "order_ids": client_ids, "trade_count": count,
                    "daily_pnl_toman": daily,
                    "reconciliation": {"ok": True, "filled": 3, "open": 0, "total": 3},
                    "message": "THREE-LEG DURABLE PAPER JOURNAL — duplicate replay; no exchange order sent.",
                }

            # Prevent an execution ID from colliding with the two-leg journal or
            # a previously recorded risk ID.
            pair_rows = db.execute(
                "select count(*)::int as n from private.paper_orders where execution_id=%s",
                (execution_id,)
            ).fetchone()
            if int(pair_rows["n"]) or (
                risk["day"] == today and execution_id in list(risk["recorded_execution_ids"] or [])
            ):
                raise RuntimeError("PAPER_TRIANGLE_EXECUTION_ID_COLLISION")

            daily = float(risk["daily_pnl_toman"]) if risk["day"] == today else 0.0
            count = int(risk["trade_count"]) if risk["day"] == today else 0
            last_trade = risk["last_trade_ts"] if risk["day"] == today else None
            loss_limit = abs(float(max_daily_loss))
            if daily <= -loss_limit:
                return {"executed": False, "error": f"TRIANGLE_PAPER_DAILY_LOSS_LIMIT ({daily:.0f} Toman)"}
            projected_daily = daily + pnl
            if projected_daily <= -loss_limit:
                return {
                    "executed": False,
                    "error": "TRIANGLE_PAPER_PROJECTED_DAILY_LOSS_LIMIT",
                    "projected_daily_pnl_toman": projected_daily,
                }
            if last_trade is not None:
                elapsed = (now - last_trade).total_seconds()
                remaining = int(cooldown_seconds - elapsed)
                if remaining > 0:
                    return {"executed": False, "error": f"TRIANGLE_PAPER_COOLDOWN:{remaining}s"}

            for leg in normalized:
                index = leg["leg_index"]
                metadata = {
                    **common_metadata, "leg_index": index,
                    "fee_rate": leg["fee_rate"], "fee_amount": leg["fee_amount"],
                    "fee_asset": leg["fee_asset"],
                }
                db.execute(
                    """insert into private.paper_triangle_legs
                       (execution_id,leg_index,client_order_id,symbol,exchange,side,
                        quantity,limit_price,filled_quantity,average_fill_price,status,metadata)
                       values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'filled',%s)""",
                    (execution_id, index, client_ids[index - 1], leg["market"],
                     exchange, leg["side"], leg["quantity"], leg["price"],
                     leg["quantity"], leg["price"], Jsonb(metadata))
                )

            new_daily = daily + pnl
            new_count = count + 1
            db.execute(
                """update private.paper_risk_state set day=%s,daily_pnl_toman=%s,
                   trade_count=%s,last_trade_ts=%s,
                   recorded_execution_ids=array_append(
                     case when day=%s then recorded_execution_ids else '{}'::text[] end,%s),
                   updated_at=%s where state_key='fiat-toman'""",
                (today, new_daily, new_count, now, today, execution_id, now)
            )
            db.execute(
                """insert into private.paper_triangle_execution_events
                   (execution_id,event_type,event_data)
                   values (%s,'paper_triangle_recorded',%s)""",
                (execution_id, Jsonb(common_metadata))
            )

            return {
                "executed": True, "paper": True, "duplicate": False,
                "exchange": exchange, "paper_pnl_toman": pnl,
                "order_ids": client_ids, "trade_count": new_count,
                "daily_pnl_toman": new_daily,
                "reconciliation": {"ok": True, "filled": 3, "open": 0, "total": 3},
                "message": "THREE-LEG DURABLE PAPER JOURNAL — atomic PostgreSQL commit; no exchange order sent.",
            }
