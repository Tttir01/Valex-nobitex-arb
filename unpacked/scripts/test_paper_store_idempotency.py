"""Rollback-only PostgreSQL integration check for durable paper idempotency.

Two store instances share one uncommitted database transaction: the first records
a simulated pair, and the second must recognize it as a duplicate. This checks
fresh-instance retry behavior, not an independent process/database connection.
The transaction is always rolled back, leaving no rows or risk-state changes.
"""
from __future__ import annotations

import os
import sys
import uuid
from unittest.mock import patch


class RollbackOnlyConnection:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, exc, tb):
        # Intentionally do not delegate to psycopg's context manager (which commits).
        return False


def main() -> int:
    dsn = os.getenv("SUPABASE_DB_URL", "").strip()
    if not dsn:
        print("PAPER_IDEMPOTENCY_TEST_FAIL: SUPABASE_DB_URL is missing")
        return 2

    try:
        import psycopg
        from psycopg.rows import dict_row
        from live.paper_store_postgres import PostgresFiatPaperStore

        connection = psycopg.connect(
            dsn, connect_timeout=10, sslmode="require", row_factory=dict_row
        )
        execution_id = "rollback-check-" + uuid.uuid4().hex
        try:
            store = PostgresFiatPaperStore(dsn)
            retry_store = PostgresFiatPaperStore(dsn)
            with patch.object(store, "_connect",
                              side_effect=lambda: RollbackOnlyConnection(connection)), \
                 patch.object(restarted_store, "_connect",
                              side_effect=lambda: RollbackOnlyConnection(connection)):
                args = dict(
                    execution_id=execution_id,
                    symbol="AUDITTESTTMN",
                    buy_exchange="nobitex",
                    sell_exchange="wallex",
                    quantity=1.0,
                    buy_price=100.0,
                    sell_price=110.0,
                    buy_cost=100.0,
                    sell_proceeds=110.0,
                    gross=10.0,
                    fees=1.0,
                    slippage_cost=0.2,
                    transfer_cost=0.3,
                    net=8.5,
                    max_daily_loss=50000.0,
                    cooldown_seconds=0,
                )
                first = store.record_pair(**args)
                # Retry through a fresh store instance; the DB transaction is shared.
                second = restarted_store.record_pair(**args)
                count = connection.execute(
                    "select count(*)::int as n from private.paper_orders where execution_id=%s",
                    (execution_id,),
                ).fetchone()["n"]

            if not first.get("executed") or first.get("duplicate") is not False:
                raise AssertionError("first call did not create a new paper pair")
            if not second.get("executed") or second.get("duplicate") is not True:
                raise AssertionError("retry was not recognized as an idempotent duplicate")
            if count != 2:
                raise AssertionError("duplicate retry created extra order legs")
            if first.get("daily_pnl_toman") != second.get("daily_pnl_toman"):
                raise AssertionError("duplicate retry changed recovered daily PnL")

            print("PAPER_IDEMPOTENCY_TEST_OK first=recorded fresh_instance_retry=duplicate legs=2 risk_unchanged=true rollback=true")
            return 0
        finally:
            connection.rollback()
            connection.close()
    except Exception as exc:
        print(f"PAPER_IDEMPOTENCY_TEST_FAIL: {type(exc).__name__}: {str(exc)[:240]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
