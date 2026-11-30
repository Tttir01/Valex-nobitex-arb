"""Offline tests for persistent exchange order journal."""
import tempfile
import unittest
from pathlib import Path

from live.exchange_order_store import ExchangeOrderStore


class ExchangeOrderStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "exchange-orders.sqlite3"
        self.store = ExchangeOrderStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def intent(self, client_id="client-001", exchange="wallex"):
        return self.store.register_intent(
            exchange=exchange, client_order_id=client_id, symbol="BTCUSDT",
            side="buy", quantity=2, limit_price=100,
        )

    def test_intent_is_persistent_and_idempotent(self):
        first = self.intent()
        second = self.intent()
        self.assertEqual(first["client_order_id"], second["client_order_id"])
        restored = ExchangeOrderStore(self.path)
        self.assertEqual(restored.get_order(exchange="wallex", client_order_id="client-001")["state"],
                         "intent_recorded")
        self.assertTrue(restored.integrity_check()["ok"])

    def test_reusing_client_id_with_different_intent_is_rejected(self):
        self.intent()
        with self.assertRaises(ValueError):
            self.store.register_intent(
                exchange="wallex", client_order_id="client-001", symbol="ETHUSDT",
                side="buy", quantity=2, limit_price=100,
            )

    def test_partial_fill_is_persisted_and_remains_unresolved(self):
        self.intent()
        row = self.store.record_snapshot(
            exchange="wallex", client_order_id="client-001",
            response={"result": {"status": "NEW", "origQty": "2",
                                 "executedQty": "0.75", "executedPrice": "100"}},
            exchange_order_id="w-123",
        )
        self.assertEqual(row["state"], "partially_filled")
        self.assertAlmostEqual(row["filled_quantity"], 0.75)
        self.assertAlmostEqual(row["remaining_quantity"], 1.25)
        self.assertEqual(len(self.store.list_unresolved()), 1)
        self.assertTrue(self.store.events(exchange="wallex", client_order_id="client-001"))

    def test_canceled_order_retains_previous_fill_and_becomes_terminal(self):
        self.intent()
        self.store.record_snapshot(
            exchange="wallex", client_order_id="client-001",
            response={"result": {"status": "NEW", "origQty": "2", "executedQty": "0.5"}},
        )
        row = self.store.record_snapshot(
            exchange="wallex", client_order_id="client-001",
            response={"result": {"status": "CANCELED", "origQty": "2", "executedQty": "0.5"}},
        )
        self.assertEqual(row["state"], "canceled")
        self.assertAlmostEqual(row["filled_quantity"], 0.5)
        self.assertEqual(self.store.list_unresolved(), [])

    def test_fill_regression_quarantines_without_erasing_known_fill(self):
        self.intent()
        self.store.record_snapshot(
            exchange="wallex", client_order_id="client-001",
            response={"result": {"status": "NEW", "origQty": "2", "executedQty": "0.5"}},
        )
        row = self.store.record_snapshot(
            exchange="wallex", client_order_id="client-001",
            response={"result": {"status": "NEW", "origQty": "2", "executedQty": "0"}},
        )
        self.assertEqual(row["state"], "quarantined")
        self.assertEqual(row["last_reason"], "exchange_fill_regressed")
        self.assertAlmostEqual(row["filled_quantity"], 0.5)

    def test_unknown_state_is_quarantined_and_never_retryable(self):
        self.intent()
        row = self.store.record_snapshot(
            exchange="wallex", client_order_id="client-001",
            response={"result": {"status": "UNRECOGNIZED", "origQty": "2", "executedQty": "0"}},
        )
        self.assertEqual(row["state"], "quarantined")
        self.assertEqual(row["decision"], "quarantine")

    def test_lookup_failure_quarantines_and_records_event(self):
        self.intent()
        row = self.store.mark_lookup_failed(
            exchange="wallex", client_order_id="client-001", error_type="TimeoutError",
        )
        self.assertEqual(row["state"], "quarantined")
        self.assertIn("status_lookup_failed", [e["event_type"] for e in
            self.store.events(exchange="wallex", client_order_id="client-001")])

    def test_duplicate_exchange_order_id_is_rejected(self):
        self.intent("client-001")
        self.intent("client-002")
        response = {"result": {"status": "NEW", "origQty": "2", "executedQty": "0"}}
        self.store.record_snapshot(exchange="wallex", client_order_id="client-001",
                                   response=response, exchange_order_id="exchange-77")
        with self.assertRaises(Exception):
            self.store.record_snapshot(exchange="wallex", client_order_id="client-002",
                                       response=response, exchange_order_id="exchange-77")

    def test_nobitex_partial_fill_is_persisted(self):
        self.intent("nobi-001", "nobitex")
        row = self.store.record_snapshot(
            exchange="nobitex", client_order_id="nobi-001",
            response={"order": {"status": "Active", "amount": "2",
                                "matchedAmount": "1", "unmatchedAmount": "1"}},
            exchange_order_id=987,
        )
        self.assertEqual(row["state"], "partially_filled")
        self.assertEqual(row["exchange_order_id"], "987")
        self.assertAlmostEqual(row["filled_quantity"], 1)

    def test_integrity_check_detects_valid_empty_database(self):
        self.assertEqual(self.store.integrity_check(),
                         {"ok": True, "sqlite": "ok", "invalid_order_rows": 0})


if __name__ == "__main__":
    unittest.main(verbosity=2)
