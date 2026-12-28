"""Process-restart PostgreSQL replay test for durable paper idempotency.

The parent process commits a uniquely named synthetic two-leg pair. A separate
Python child process opens a fresh PostgreSQL connection and retries that pair;
the retry must be recognized as a duplicate without changing risk state. Only
the test's random fixture rows are deleted in the parent's finally block.
"""
from __future__ import annotations

import os
import subprocess
import sys
import uuid

from psycopg.rows import dict_row
import psycopg


def connect(dsn: str):
    return psycopg.connect(
        dsn, connect_timeout=10, sslmode="require", row_factory=dict_row
    )


def retry_in_fresh_process(dsn: str, execution_id: str) -> int:
    from live.paper_store_postgres import PostgresFiatPaperStore

    store = PostgresFiatPaperStore(dsn)
    result = store.record_pair(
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
    if not result.get("executed") or result.get("duplicate") is not True:
        raise AssertionError("fresh-process retry was not recognized as duplicate")
    print("PAPER_IDEMPOTENCY_CHILD_OK duplicate=true")
    return 0


def main() -> int:
    dsn = os.getenv("SUPABASE_TEST_DB_URL", "").strip()
    if not dsn:
        print("PAPER_IDEMPOTENCY_TEST_FAIL: SUPABASE_TEST_DB_URL is missing")
        return 2

    # Child mode deliberately runs in a separate interpreter/process.
    if len(sys.argv) > 1 and sys.argv[1] == "--retry-child":
        try:
            execution_id = os.getenv("PAPER_TEST_EXECUTION_ID", "").strip()
            if not execution_id:
                raise RuntimeError("PAPER_TEST_EXECUTION_ID is missing")
            return retry_in_fresh_process(dsn, execution_id)
        except Exception as exc:
            print(f"PAPER_IDEMPOTENCY_CHILD_FAIL: {type(exc).__name__}: {str(exc)[:200]}")
            return 1

    execution_id = "process-restart-check-" + uuid.uuid4().hex
    metadata = {
        "mode": "paper",
        "execution_id": execution_id,
        "net_pnl_toman": 0.0,
        "test_fixture": True,
    }
    seeded = False
    try:
        from psycopg.types.json import Jsonb

        # Snapshot production risk state; the fixture must never mutate it.
        with connect(dsn) as db:
            before = db.execute(
                "select day,daily_pnl_toman,trade_count,last_trade_ts,recorded_execution_ids "
                "from private.paper_risk_state where state_key='fiat-toman'"
            ).fetchone()
            if before is None:
                raise RuntimeError("PAPER_RISK_STATE_UNAVAILABLE")

        # Commit only two synthetic order rows, without changing risk state.
        with connect(dsn) as db:
            db.execute(
                """insert into private.paper_orders
                   (client_order_id,execution_id,symbol,exchange,side,quantity,
                    limit_price,filled_quantity,average_fill_price,status,metadata)
                   values (%s,%s,%s,%s,%s,%s,%s,%s,%s,'filled',%s),
                          (%s,%s,%s,%s,%s,%s,%s,%s,%s,'filled',%s)""",
                (
                    execution_id + "-buy", execution_id, "AUDITTESTTMN",
                    "nobitex", "buy", 1.0, 100.0, 1.0, 100.0, Jsonb(metadata),
                    execution_id + "-sell", execution_id, "AUDITTESTTMN",
                    "wallex", "sell", 1.0, 110.0, 1.0, 110.0, Jsonb(metadata),
                ),
            )
        seeded = True

        # Launch a genuinely separate interpreter and database connection.
        child_env = os.environ.copy()
        child_env["PAPER_TEST_EXECUTION_ID"] = execution_id
        child = subprocess.run(
            [sys.executable, os.path.abspath(__file__), "--retry-child"],
            env=child_env,
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )
        if child.stdout:
            print(child.stdout.strip())
        if child.stderr:
            print("PAPER_IDEMPOTENCY_CHILD_STDERR: " + child.stderr[-1200:])
        if child.returncode != 0 or "PAPER_IDEMPOTENCY_CHILD_OK duplicate=true" not in child.stdout:
            raise AssertionError(
                f"fresh-process retry failed with exit={child.returncode}"
            )

        with connect(dsn) as db:
            rows = db.execute(
                "select count(*)::int as n from private.paper_orders where execution_id=%s",
                (execution_id,),
            ).fetchone()["n"]
            after = db.execute(
                "select day,daily_pnl_toman,trade_count,last_trade_ts,recorded_execution_ids "
                "from private.paper_risk_state where state_key='fiat-toman'"
            ).fetchone()
        if rows != 2:
            raise AssertionError(f"expected exactly 2 fixture legs, got {rows}")
        if before != after:
            raise AssertionError("fresh-process duplicate replay changed durable risk state")

        print(
            "PAPER_IDEMPOTENCY_TEST_OK committed_pair=2 fresh_process_retry=duplicate "
            "risk_unchanged=true cleanup=scheduled"
        )
        return 0
    except Exception as exc:
        print(f"PAPER_IDEMPOTENCY_TEST_FAIL: {type(exc).__name__}: {str(exc)[:240]}")
        return 1
    finally:
        # Restrict cleanup to this test's random ID; never delete or update risk state.
        if seeded:
            try:
                with connect(dsn) as db:
                    db.execute(
                        "delete from private.paper_execution_events where execution_id=%s",
                        (execution_id,),
                    )
                    db.execute(
                        "delete from private.paper_orders where execution_id=%s",
                        (execution_id,),
                    )
                print("PAPER_IDEMPOTENCY_TEST_CLEANUP_OK")
            except Exception as cleanup_exc:
                print(
                    "PAPER_IDEMPOTENCY_TEST_CLEANUP_FAIL: "
                    f"{type(cleanup_exc).__name__}: {str(cleanup_exc)[:180]}"
                )
                raise


if __name__ == "__main__":
    sys.exit(main())
