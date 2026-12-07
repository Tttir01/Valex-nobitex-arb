"""Optional live PostgreSQL integration tests for the durable order journal.

These tests never call exchange APIs or submit orders. They run only when the
SUPABASE_DB_URL GitHub secret is configured.
"""
import os
import unittest
from uuid import uuid4

from live.exchange_order_store_postgres import PostgresExchangeOrderStore


@unittest.skipUnless(os.getenv("SUPABASE_DB_URL"), "SUPABASE_DB_URL is not configured")
class PostgresOrderJournalIntegrationTests(unittest.TestCase):
    def test_durable_intent_one_shot_gate_partial_fill_and_quarantine(self):
        store = PostgresExchangeOrderStore()
        suffix = uuid4().hex[:20]
        records = [("wallex", "w-" + suffix), ("nobitex", "n-" + suffix)]
        try:
            for exchange, client_id in records:
                store.register_intent(
                    exchange=exchange, client_order_id=client_id,
                    symbol="BTCUSDT", side="buy", quantity=2, limit_price=50000,
                )
                marked = store.begin_submission(
                    exchange=exchange, client_order_id=client_id
                )
                self.assertEqual(marked["state"], "submission_attempted")
                with self.assertRaisesRegex(RuntimeError, "DUPLICATE_SUBMISSION_BLOCKED"):
                    store.begin_submission(exchange=exchange, client_order_id=client_id)

            partial = store.record_snapshot(
                exchange="nobitex", client_order_id=records[1][1],
                response={"status": "ok", "order": {
                    "status": "Active", "amount": "2",
                    "matchedAmount": "0.5", "unmatchedAmount": "1.5",
                }},
                exchange_order_id="test-" + suffix,
            )
            self.assertEqual(partial["state"], "partially_filled")
            self.assertAlmostEqual(float(partial["filled_quantity"]), 0.5)
            self.assertAlmostEqual(float(partial["remaining_quantity"]), 1.5)

            quarantined = store.mark_lookup_failed(
                exchange="wallex", client_order_id=records[0][1],
                error_type="TimeoutError",
            )
            self.assertEqual(quarantined["state"], "quarantined")
            self.assertFalse(any(
                row["client_order_id"] == records[0][1]
                and row["decision"] == "retry_allowed"
                for row in store.list_unresolved()
            ))
            self.assertTrue(store.integrity_check()["ok"])
            self.assertGreaterEqual(
                len(store.events(exchange="nobitex", client_order_id=records[1][1])), 2
            )
        finally:
            with store._connect() as db:
                for exchange, client_id in records:
                    db.execute(
                        "delete from private.exchange_order_events where exchange=%s and client_order_id=%s",
                        (exchange, client_id),
                    )
                    db.execute(
                        "delete from private.exchange_orders where exchange=%s and client_order_id=%s",
                        (exchange, client_id),
                    )


if __name__ == "__main__":
    unittest.main(verbosity=2)
