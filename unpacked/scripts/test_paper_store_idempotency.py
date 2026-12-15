"""Independent-connection PostgreSQL replay test for durable paper idempotency.

A uniquely named, synthetic two-leg pair is committed by one connection. A new
store instance then retries it through its own independent connection and must
recognize the committed pair as a duplicate. Test rows/events are deleted in a
finally block; the production risk row is verified unchanged and never updated.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone


def connect(dsn: str):
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(
        dsn, connect_timeout=10, sslmode="require", row_factory=dict_row
    )


def main() -> int:
    dsn = os.getenv("SUPABASE_DB_URL", "").strip()
    if not dsn:
        print("PAPER_IDEMPOTENCY_TEST_FAIL: SUPABASE_DB_URL is missing")
        return 2

    execution_id = "connection-restart-check-" + uuid.uuid4().hex
    client_time = datetime.now(timezone.utc)
    metadata = {
        "mode": "paper",
        "execution_id": execution_id,
        "net_pnl_toman": 0.0,
        "test_fixture": True,
    }
    seeded = False
    try:
        from psycopg.types.json import Jsonb
        from live.paper_store_postgres import PostgresFiatPaperStore

        # Capture risk state for a strict no-mutation assertion.
        with connect(dsn) as db:
            before = db.execute(
                "select day,daily_pnl_toman,trade_count,last_trade_ts,recorded_execution_ids "
                "from private.paper_risk_state where state_key='fiat-toman'"
            ).fetchone()
            if before is None:
                raise RuntimeError("PAPER_RISK_STATE_UNAVAILABLE")

        # Seed a committed synthetic pair on connection A, without touching risk state.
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

        # A new store object uses its own real connection (no patched _connect).
        store_after_reconnect = PostgresFiatPaperStore(dsn)
        result = store_after_reconnect.record_pair(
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
            raise AssertionError("independent-connection retry was not recognized as duplicate")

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
            raise AssertionError(f"expected exactly 2 committed fixture legs, got {rows}")
        if before != after:
            raise AssertionError("duplicate replay changed durable risk state")

        print(
            "PAPER_IDEMPOTENCY_TEST_OK committed_pair=2 independent_connection_retry=duplicate "
            "risk_unchanged=true cleanup=scheduled"
        )
        return 0
    except Exception as exc:
        print(f"PAPER_IDEMPOTENCY_TEST_FAIL: {type(exc).__name__}: {str(exc)[:240]}")
        return 1
    finally:
        # Delete only this test's random execution ID; never alter the risk row.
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
