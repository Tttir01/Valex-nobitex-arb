"""Read-only consistency audit for the durable Toman paper journal.

This script never inserts, updates, or deletes rows. It validates the current
UTC-day risk snapshot against its recorded two-leg paper executions.
"""
from __future__ import annotations

import os
import sys
from decimal import Decimal, InvalidOperation


TOLERANCE = Decimal("0.0001")


def main() -> int:
    dsn = os.getenv("SUPABASE_DB_URL", "").strip()
    if not dsn:
        print("PAPER_DB_AUDIT_FAIL: SUPABASE_DB_URL is missing")
        return 2

    try:
        import psycopg
    except ImportError:
        print("PAPER_DB_AUDIT_FAIL: psycopg is not installed")
        return 2

    try:
        with psycopg.connect(dsn, connect_timeout=10, sslmode="require") as conn:
            with conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
                state = conn.execute(
                    """select day, daily_pnl_toman, trade_count, recorded_execution_ids
                       from private.paper_risk_state
                       where state_key = 'fiat-toman'"""
                ).fetchone()
                if state is None:
                    raise RuntimeError("paper risk state row is missing")

                day, daily_pnl_raw, trade_count, execution_ids = state
                execution_ids = list(execution_ids or [])
                if len(execution_ids) != len(set(execution_ids)):
                    raise RuntimeError("duplicate execution IDs in risk state")
                if int(trade_count) != len(execution_ids):
                    raise RuntimeError("risk trade_count does not match recorded execution IDs")

                rows = conn.execute(
                    """select execution_id, exchange, side, quantity, status,
                              metadata ->> 'net_pnl_toman' as net_pnl_toman
                       from private.paper_orders
                       where created_at::date = %s or execution_id = any(%s)
                       order by execution_id, side""",
                    (day, execution_ids),
                ).fetchall()
                triangle_rows = conn.execute(
                    """select execution_id, leg_index, exchange, side, quantity, status,
                              metadata ->> 'net_pnl_toman' as net_pnl_toman
                       from private.paper_triangle_legs
                       where created_at::date = %s or execution_id = any(%s)
                       order by execution_id, leg_index""",
                    (day, execution_ids),
                ).fetchall()

        by_execution: dict[str, list[tuple]] = {}
        for row in rows:
            by_execution.setdefault(row[0], []).append(row)
        triangles_by_execution: dict[str, list[tuple]] = {}
        for row in triangle_rows:
            triangles_by_execution.setdefault(row[0], []).append(row)

        all_execution_ids = set(by_execution) | set(triangles_by_execution)
        unexpected = all_execution_ids - set(execution_ids)
        missing = set(execution_ids) - all_execution_ids
        if unexpected:
            raise RuntimeError("today's paper journal contains unregistered executions")
        if missing:
            raise RuntimeError("risk state references missing paper journal executions")

        ledger_total = Decimal("0")
        for execution_id in execution_ids:
            pair_legs = by_execution.get(execution_id, [])
            triangle_legs = triangles_by_execution.get(execution_id, [])
            if pair_legs and triangle_legs:
                raise RuntimeError("execution ID is shared by pair and triangle journals")
            if pair_legs:
                if len(pair_legs) != 2:
                    raise RuntimeError("cross-exchange execution does not contain exactly two legs")
                venues = {str(leg[1]).lower() for leg in pair_legs}
                sides = {str(leg[2]).lower() for leg in pair_legs}
                statuses = {str(leg[4]).lower() for leg in pair_legs}
                if venues != {"wallex", "nobitex"}:
                    raise RuntimeError("cross-exchange execution venues are invalid")
                if sides != {"buy", "sell"}:
                    raise RuntimeError("cross-exchange execution sides are invalid")
                if statuses != {"filled"}:
                    raise RuntimeError("cross-exchange execution contains a non-filled leg")
                quantities = {Decimal(str(leg[3])) for leg in pair_legs}
                if len(quantities) != 1 or next(iter(quantities)) <= 0:
                    raise RuntimeError("cross-exchange execution quantities do not match")
                pnl_values = {Decimal(str(leg[5])) for leg in pair_legs if leg[5] is not None}
                if len(pnl_values) != 1:
                    raise RuntimeError("cross-exchange legs do not share one valid net PnL value")
                ledger_total += next(iter(pnl_values))
                continue

            if len(triangle_legs) != 3:
                raise RuntimeError("triangle execution does not contain exactly three legs")
            leg_indexes = [int(leg[1]) for leg in triangle_legs]
            venues = {str(leg[2]).lower() for leg in triangle_legs}
            sides = {str(leg[3]).lower() for leg in triangle_legs}
            statuses = {str(leg[5]).lower() for leg in triangle_legs}
            if leg_indexes != [1, 2, 3]:
                raise RuntimeError("triangle leg indexes are incomplete or out of order")
            if len(venues) != 1 or not venues.issubset({"wallex", "nobitex"}):
                raise RuntimeError("triangle legs do not belong to one supported exchange")
            if sides - {"buy", "sell"} or len(sides) != 2:
                raise RuntimeError("triangle sides are invalid")
            if statuses != {"filled"}:
                raise RuntimeError("triangle execution contains a non-filled leg")
            if any(Decimal(str(leg[4])) <= 0 for leg in triangle_legs):
                raise RuntimeError("triangle execution contains a non-positive quantity")
            pnl_values = {Decimal(str(leg[6])) for leg in triangle_legs if leg[6] is not None}
            if len(pnl_values) != 1:
                raise RuntimeError("triangle legs do not share one valid net PnL value")
            ledger_total += next(iter(pnl_values))

        try:
            risk_total = Decimal(str(daily_pnl_raw))
        except (InvalidOperation, TypeError) as exc:
            raise RuntimeError("risk PnL is not numeric") from exc
        if abs(ledger_total - risk_total) > TOLERANCE:
            raise RuntimeError("risk PnL does not reconcile with the durable paper ledger")

        print(
            "PAPER_DB_AUDIT_OK "
            f"day={day} executions={len(execution_ids)} "
            f"filled_legs={sum(len(v) for v in by_execution.values()) + sum(len(v) for v in triangles_by_execution.values())} "
            f"risk_pnl_toman={risk_total:.8f} "
            f"ledger_pnl_toman={ledger_total:.8f}"
        )
        return 0
    except Exception as exc:
        print(f"PAPER_DB_AUDIT_FAIL: {type(exc).__name__}: {str(exc)[:240]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
