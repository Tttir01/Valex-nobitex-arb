"""Offline tests for persistent exchange order journal."""
import tempfile
import unittest
from pathlib import Path

from live.exchange_order_store import (ExchangeOrderStore, reconcile_order_by_client_id,
                                       reconcile_unresolved_orders)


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


    def test_nobitex_snapshot_persists_numeric_exchange_id_for_future_recovery(self):
        self.intent("nobi-id-001", "nobitex")
        row = self.store.record_snapshot(
            exchange="nobitex", client_order_id="nobi-id-001",
            response={"order": {
                "id": 987654321, "status": "Active", "amount": "2",
                "matchedAmount": "0.5", "unmatchedAmount": "1.5",
            }},
        )
        self.assertEqual(row["exchange_order_id"], "987654321")
        restored = ExchangeOrderStore(self.path)
        self.assertEqual(
            restored.get_order(exchange="nobitex", client_order_id="nobi-id-001")["exchange_order_id"],
            "987654321",
        )

    def test_wallex_reconciliation_uses_readonly_client_order_status(self):
        self.intent()
        class FakeWallex:
            def order_status(self, client_order_id):
                self.asserted_id = client_order_id
                return {"status": "FILLED", "origQty": "2", "executedQty": "2"}
        api = FakeWallex()
        result = reconcile_order_by_client_id(self.store, api, "wallex", "client-001")
        self.assertEqual(api.asserted_id, "client-001")
        self.assertEqual(result["lookup"], "success")
        self.assertEqual(result["record"]["state"], "filled")
        self.assertFalse(result["retry_allowed"])

    def test_nobitex_reconciliation_prefers_known_numeric_exchange_id(self):
        self.intent("nobi-002", "nobitex")
        self.store.record_snapshot(
            exchange="nobitex", client_order_id="nobi-002",
            response={"order": {"status": "Active", "amount": "2",
                                "matchedAmount": "0", "unmatchedAmount": "2"}},
            exchange_order_id=7654321,
        )
        class FakeNobitex:
            def order_status(self, order_id=None, client_order_id=None):
                self.asserted = (order_id, client_order_id)
                return {"status": "ok", "order": {
                    "status": "Done", "amount": "2", "matchedAmount": "2",
                    "unmatchedAmount": "0"
                }}
        api = FakeNobitex()
        result = reconcile_order_by_client_id(self.store, api, "nobitex", "nobi-002")
        self.assertEqual(api.asserted, (7654321, None))
        self.assertEqual(result["record"]["state"], "filled")

    def test_nobitex_reconciliation_falls_back_to_client_id_when_exchange_id_unknown(self):
        self.intent("nobi-003", "nobitex")
        class FakeNobitex:
            def order_status(self, order_id=None, client_order_id=None):
                self.asserted = (order_id, client_order_id)
                return {"status": "ok", "order": {
                    "status": "Active", "amount": "2", "matchedAmount": "1",
                    "unmatchedAmount": "1"
                }}
        api = FakeNobitex()
        result = reconcile_order_by_client_id(self.store, api, "nobitex", "nobi-003")
        self.assertEqual(api.asserted, (None, "nobi-003"))
        self.assertEqual(result["record"]["state"], "partially_filled")

    def test_reconciliation_failure_quarantines_order(self):
        self.intent()
        class Offline:
            def order_status(self, client_order_id):
                raise TimeoutError("network unavailable")
        result = reconcile_order_by_client_id(self.store, Offline(), "wallex", "client-001")
        self.assertEqual(result["lookup"], "failed")
        self.assertEqual(result["record"]["state"], "quarantined")
        self.assertFalse(result["retry_allowed"])

    def test_integrity_check_detects_valid_empty_database(self):
        self.assertEqual(self.store.integrity_check(),
                         {"ok": True, "sqlite": "ok", "invalid_order_rows": 0})


    def test_restart_recovery_sweep_reconciles_both_venues_and_persists(self):
        self.intent("wallex-restart", "wallex")
        self.intent("nobi-restart", "nobitex")

        class FakeWallex:
            def __init__(self): self.calls = []
            def order_status(self, client_order_id):
                self.calls.append(client_order_id)
                return {"result": {"status": "FILLED", "origQty": "2",
                                   "executedQty": "2", "executedPrice": "100"}}

        class FakeNobitex:
            def __init__(self): self.calls = []
            def order_status(self, order_id=None, client_order_id=None):
                self.calls.append((order_id, client_order_id))
                return {"status": "ok", "order": {
                    "status": "Done", "amount": "2", "matchedAmount": "2",
                    "unmatchedAmount": "0", "averagePrice": "100"
                }}

        wallex, nobitex = FakeWallex(), FakeNobitex()
        # Re-open the DB to simulate a fresh process after a crash/restart.
        restarted = ExchangeOrderStore(self.path)
        result = reconcile_unresolved_orders(restarted, wallex, nobitex)
        self.assertEqual(result["checked"], 2)
        self.assertEqual(result["unresolved_remaining"], 0)
        self.assertTrue(result["integrity"]["ok"])
        self.assertFalse(result["safe_to_submit"])
        self.assertEqual(wallex.calls, ["wallex-restart"])
        self.assertEqual(nobitex.calls, [(None, "nobi-restart")])
        self.assertEqual(restarted.get_order(
            exchange="wallex", client_order_id="wallex-restart")["state"], "filled")
        self.assertEqual(restarted.get_order(
            exchange="nobitex", client_order_id="nobi-restart")["state"], "filled")

    def test_restart_recovery_sweep_quarantines_failed_lookup_without_retry(self):
        self.intent("wallex-timeout", "wallex")

        class OfflineWallex:
            def order_status(self, client_order_id):
                raise TimeoutError("offline")

        class UnusedNobitex:
            def order_status(self, order_id=None, client_order_id=None):
                raise AssertionError("Nobitex must not be called")

        restarted = ExchangeOrderStore(self.path)
        result = reconcile_unresolved_orders(
            restarted, OfflineWallex(), UnusedNobitex()
        )
        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["unresolved_remaining"], 1)
        self.assertEqual(result["results"][0]["state"], "quarantined")
        self.assertFalse(result["results"][0]["retry_allowed"])
        self.assertFalse(result["safe_to_submit"])



    def test_submission_marker_is_durable_and_consumes_intent_once(self):
        self.intent("one-shot-001")
        marked = self.store.begin_submission(
            exchange="wallex", client_order_id="one-shot-001"
        )
        self.assertEqual(marked["state"], "submission_attempted")
        self.assertFalse(marked["decision"] == "retry_allowed")
        self.assertIn("submission_attempted", [
            e["event_type"] for e in self.store.events(
                exchange="wallex", client_order_id="one-shot-001"
            )
        ])
        restarted = ExchangeOrderStore(self.path)
        persisted = restarted.get_order(
            exchange="wallex", client_order_id="one-shot-001"
        )
        self.assertEqual(persisted["state"], "submission_attempted")
        with self.assertRaisesRegex(RuntimeError, "DUPLICATE_SUBMISSION_BLOCKED"):
            restarted.begin_submission(
                exchange="wallex", client_order_id="one-shot-001"
            )

    def test_quarantined_or_partial_intent_cannot_be_submitted_again(self):
        self.intent("one-shot-002")
        self.store.mark_lookup_failed(
            exchange="wallex", client_order_id="one-shot-002",
            error_type="TimeoutError",
        )
        with self.assertRaisesRegex(RuntimeError, "DUPLICATE_SUBMISSION_BLOCKED"):
            self.store.begin_submission(
                exchange="wallex", client_order_id="one-shot-002"
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
