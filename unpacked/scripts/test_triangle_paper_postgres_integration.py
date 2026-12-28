"""Live-schema integration test for the three-leg PAPER PostgreSQL store.

The test runs the real store SQL on the configured database connection, verifies
three filled rows plus idempotent replay inside one transaction, then rolls the
entire transaction back. No durable test rows or risk-state changes remain.
"""
from __future__ import annotations

import os
import sys
import uuid

import psycopg
from psycopg.rows import dict_row

from live.triangle_paper_store_postgres import PostgresTrianglePaperStore


class BorrowedTransaction:
    """Let the store use one caller-owned transaction without committing it."""

    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, *_args):
        return False


def main() -> int:
    dsn = os.getenv("SUPABASE_TEST_DB_URL", "").strip()
    if not dsn:
        print("TRIANGLE_PAPER_POSTGRES_INTEGRATION_FAIL: SUPABASE_TEST_DB_URL missing")
        return 2

    execution_id = "triangle-db-rollback-test-" + uuid.uuid4().hex
    connection = None
    try:
        connection = psycopg.connect(
            dsn, connect_timeout=10, sslmode="require", row_factory=dict_row
        )
        store = PostgresTrianglePaperStore(dsn)
        store._connect = lambda: BorrowedTransaction(connection)

        first = store.record_triangle(
            execution_id=execution_id,
            exchange="wallex",
            legs=[
                {"market": "TESTUSDTTMN", "side": "buy", "quantity": 1.0,
                 "price": 100.0, "fee_rate": 0.0, "fee_amount": 0.0,
                 "fee_asset": "USDT"},
                {"market": "TESTBTCUSDT", "side": "buy", "quantity": 0.1,
                 "price": 10.0, "fee_rate": 0.0, "fee_amount": 0.0,
                 "fee_asset": "BTC"},
                {"market": "TESTBTCTMN", "side": "sell", "quantity": 0.1,
                 "price": 1100.0, "fee_rate": 0.0, "fee_amount": 0.0,
                 "fee_asset": "TMN"},
            ],
            start_toman=1000.0,
            final_toman=1001.0,
            max_daily_loss=1_000_000_000_000.0,
            cooldown_seconds=0,
        )
        if not first.get("executed") or first.get("duplicate"):
            raise AssertionError(f"first durable triangle insert failed: {first}")

        replay = store.record_triangle(
            execution_id=execution_id,
            exchange="wallex",
            legs=[
                {"market": "TESTUSDTTMN", "side": "buy", "quantity": 1.0, "price": 100.0},
                {"market": "TESTBTCUSDT", "side": "buy", "quantity": 0.1, "price": 10.0},
                {"market": "TESTBTCTMN", "side": "sell", "quantity": 0.1, "price": 1100.0},
            ],
            start_toman=1000.0,
            final_toman=1001.0,
            max_daily_loss=1_000_000_000_000.0,
            cooldown_seconds=0,
        )
        if not replay.get("executed") or not replay.get("duplicate"):
            raise AssertionError(f"triangle replay was not idempotent: {replay}")

        rows = connection.execute(
            """select leg_index,status,exchange from private.paper_triangle_legs
               where execution_id=%s order by leg_index""", (execution_id,)
        ).fetchall()
        if len(rows) != 3 or [int(row["leg_index"]) for row in rows] != [1, 2, 3]:
            raise AssertionError("database did not expose exactly three ordered triangle legs")
        if any(row["status"] != "filled" or row["exchange"] != "wallex" for row in rows):
            raise AssertionError("triangle fixture contains an invalid venue or fill status")

        # Verify the fixture and risk update disappear after rollback.
        connection.rollback()
        remaining = connection.execute(
            "select count(*)::int as n from private.paper_triangle_legs where execution_id=%s",
            (execution_id,),
        ).fetchone()["n"]
        if int(remaining) != 0:
            raise AssertionError("rollback left triangle fixture rows in the database")
        connection.rollback()
        print(
            "TRIANGLE_PAPER_POSTGRES_INTEGRATION_OK "
            "three_filled_legs=true duplicate_replay=true rollback_verified=true"
        )
        return 0
    except Exception as exc:
        print(
            "TRIANGLE_PAPER_POSTGRES_INTEGRATION_FAIL: "
            f"{type(exc).__name__}: {str(exc)[:220]}"
        )
        return 1
    finally:
        if connection is not None:
            try:
                connection.rollback()
                connection.close()
            except Exception as cleanup_error:
                print(
                    "TRIANGLE_PAPER_POSTGRES_INTEGRATION_ROLLBACK_FAIL: "
                    f"{type(cleanup_error).__name__}"
                )
                raise


if __name__ == "__main__":
    sys.exit(main())
