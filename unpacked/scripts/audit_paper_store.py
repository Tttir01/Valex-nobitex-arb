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

        by_execution: dict[str, list[tuple]] = {}
        for row in rows:
            by_execution.setdefault(row[0], []).append(row)

        unexpected = set(by_execution) - set(execution_ids)
        missing = set(execution_ids) - set(by_execution)
        if unexpected:
            raise RuntimeError("today's paper orders contain unregistered executions")
        if missing:
            raise RuntimeError("risk state references missing paper order pairs")

        ledger_total = Decimal("0")
        for execution_id in execution_ids:
            legs = by_execution[execution_id]
            if len(legs) != 2:
                raise RuntimeError("execution does not contain exactly two order legs")
            venues = {str(leg[1]).lower() for leg in legs}
            sides = {str(leg[2]).lower() for leg in legs}
            statuses = {str(leg[4]).lower() for leg in legs}
            if venues != {"wallex", "nobitex"}:
                raise RuntimeError("execution venues are not one Wallex and one Nobitex")
            if sides != {"buy", "sell"}:
                raise RuntimeError("execution sides are not exactly buy and sell")
            if statuses != {"filled"}:
                raise RuntimeError("execution contains a non-filled paper leg")
            quantities = {Decimal(str(leg[3])) for leg in legs}
            if len(quantities) != 1 or next(iter(quantities)) <= 0:
                raise RuntimeError("execution quantities do not match")
            pnl_values = {Decimal(str(leg[5])) for leg in legs if leg[5] is not None}
            if len(pnl_values) != 1:
                raise RuntimeError("two legs do not share one valid net PnL value")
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
            f"filled_legs={sum(len(v) for v in by_execution.values())} "
            f"risk_pnl_toman={risk_total:.8f} "
            f"ledger_pnl_toman={ledger_total:.8f}"
        )
        return 0
    except Exception as exc:
        print(f"PAPER_DB_AUDIT_FAIL: {type(exc).__name__}: {str(exc)[:240]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
