"""Offline tests for paper ledger; no network or exchange credentials required."""
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from live.paper_ledger import PaperLedger


def _create_order_in_process(path, worker_id):
    ledger = PaperLedger(path)
    order = ledger.create_order(
        client_order_id="multiprocess-client", symbol="BTCUSDT",
        exchange="wallex", side="buy", quantity=2.0, limit_price=100.0)
    return order.order_id



class PaperLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "paper-orders.json"
        self.ledger = PaperLedger(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def order(self, client_id="client-1"):
        return self.ledger.create_order(
            client_order_id=client_id, symbol="BTCUSDT", exchange="wallex",
            side="buy", quantity=2.0, limit_price=100.0)

    def test_create_is_idempotent_and_persistent(self):
        first = self.order()
        second = self.order()
        self.assertEqual(first.order_id, second.order_id)
        restored = PaperLedger(self.path)
        self.assertEqual(len(restored.list_orders()), 1)
        self.assertTrue(restored.reconcile()["ok"])

    def test_concurrent_same_client_id_is_idempotent(self):
        from concurrent.futures import ThreadPoolExecutor

        def create():
            return self.order(client_id="parallel-client")

        with ThreadPoolExecutor(max_workers=12) as pool:
            orders = list(pool.map(lambda _: create(), range(48)))

        self.assertEqual(len({order.order_id for order in orders}), 1)
        self.assertEqual(len(self.ledger.list_orders()), 1)
        self.assertTrue(self.ledger.reconcile()["ok"])

    def test_multiprocess_same_client_id_is_idempotent(self):
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(max_workers=6) as pool:
            order_ids = list(pool.map(
                _create_order_in_process, [str(self.path)] * 24, range(24)))

        self.assertEqual(len(set(order_ids)), 1)
        restored = PaperLedger(self.path)
        self.assertEqual(len(restored.list_orders()), 1)
        self.assertTrue(restored.reconcile()["ok"])

    def test_duplicate_client_id_with_changed_payload_is_rejected(self):
        self.order()
        with self.assertRaises(ValueError):
            self.ledger.create_order(client_order_id="client-1", symbol="ETHUSDT",
                exchange="wallex", side="buy", quantity=2, limit_price=100)

    def test_partial_then_full_fill_and_weighted_average(self):
        order = self.order()
        partial = self.ledger.apply_fill(order.order_id, 0.5, 100)
        self.assertEqual(partial.status, "partially_filled")
        filled = self.ledger.apply_fill(order.order_id, 1.5, 102)
        self.assertEqual(filled.status, "filled")
        self.assertAlmostEqual(filled.average_fill_price, 101.5)
        with self.assertRaises(ValueError):
            self.ledger.apply_fill(order.order_id, 0.1, 100)
        self.assertTrue(self.ledger.reconcile()["ok"])

    def test_overfill_is_rejected(self):
        order = self.order()
        with self.assertRaises(ValueError):
            self.ledger.apply_fill(order.order_id, 2.1, 100)

    def test_partial_order_can_be_canceled_and_keeps_fills(self):
        order = self.order()
        self.ledger.apply_fill(order.order_id, 0.25, 99)
        canceled = self.ledger.cancel_order(order.order_id)
        self.assertEqual(canceled.status, "canceled")
        self.assertEqual(canceled.filled_quantity, 0.25)
        with self.assertRaises(ValueError):
            self.ledger.cancel_order(order.order_id)
        self.assertTrue(self.ledger.reconcile()["ok"])

    def test_non_finite_order_and_fill_values_are_rejected(self):
        order = self.order()
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    self.ledger.create_order(
                        client_order_id=f"bad-{str(bad)}", symbol="BTCUSDT",
                        exchange="wallex", side="buy", quantity=bad, limit_price=100)
                with self.assertRaises(ValueError):
                    self.ledger.create_order(
                        client_order_id=f"bad-price-{str(bad)}", symbol="BTCUSDT",
                        exchange="wallex", side="buy", quantity=1, limit_price=bad)
                with self.assertRaises(ValueError):
                    self.ledger.apply_fill(order.order_id, bad, 100)
                with self.assertRaises(ValueError):
                    self.ledger.apply_fill(order.order_id, 0.1, bad)
        self.assertTrue(self.ledger.reconcile()["ok"])

    def test_mutations_roll_back_when_persistence_fails(self):
        with patch.object(self.ledger, "_save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.order(client_id="failed-create")
        self.assertEqual(self.ledger.list_orders(), [])
        self.assertFalse(self.path.exists())

        order = self.order(client_id="stable-order")
        with patch.object(self.ledger, "_save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.ledger.apply_fill(order.order_id, 0.5, 100)
        after_failed_fill = self.ledger.get_order(order.order_id)
        self.assertEqual(after_failed_fill.status, "open")
        self.assertEqual(after_failed_fill.filled_quantity, 0.0)

        with patch.object(self.ledger, "_save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.ledger.cancel_order(order.order_id)
        after_failed_cancel = self.ledger.get_order(order.order_id)
        self.assertEqual(after_failed_cancel.status, "open")
        self.assertEqual(after_failed_cancel.filled_quantity, 0.0)
        self.assertTrue(self.ledger.reconcile()["ok"])

    def test_atomic_replace_failure_preserves_previous_file_and_cleans_temp(self):
        original = self.order(client_id="durable-order")
        before = self.path.read_text(encoding="utf-8")
        with patch("live.paper_ledger.os.replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                self.ledger.apply_fill(original.order_id, 0.5, 101)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        leftovers = {item.name for item in self.path.parent.glob(self.path.name + "*")}
        self.assertEqual(leftovers, {self.path.name, self.path.name + ".lock"})
        restored = PaperLedger(self.path).get_order(original.order_id)
        self.assertEqual(restored.status, "open")
        self.assertEqual(restored.filled_quantity, 0.0)
        self.assertTrue(PaperLedger(self.path).reconcile()["ok"])

    def test_invalid_quantity_and_price_are_rejected(self):
        with self.assertRaises(ValueError):
            self.ledger.create_order(client_order_id="x", symbol="BTCUSDT",
                exchange="wallex", side="buy", quantity=0, limit_price=100)
        with self.assertRaises(ValueError):
            self.ledger.create_order(client_order_id="y", symbol="BTCUSDT",
                exchange="wallex", side="buy", quantity=1, limit_price=-1)


    def test_corrupt_json_fails_closed_without_overwriting_file(self):
        self.path.write_text("{not valid json", encoding="utf-8")
        before = self.path.read_text(encoding="utf-8")
        with self.assertRaises(ValueError):
            # JSONDecodeError is a ValueError; corruption must not be silently reset.
            PaperLedger(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_non_paper_ledger_mode_fails_closed_without_overwriting_file(self):
        self.path.write_text('{"mode": "live", "orders": []}', encoding="utf-8")
        before = self.path.read_text(encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid paper ledger format"):
            PaperLedger(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_missing_or_invalid_orders_collection_fails_closed(self):
        for payload in ('{"mode": "paper"}', '{"mode": "paper", "orders": {}}'):
            with self.subTest(payload=payload):
                self.path.write_text(payload, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Invalid paper ledger format"):
                    PaperLedger(self.path)
                self.assertEqual(self.path.read_text(encoding="utf-8"), payload)

    def test_duplicate_order_identifiers_fail_closed(self):
        order = self.order()
        import json
        record = json.loads(self.path.read_text(encoding="utf-8"))["orders"][0]
        duplicate = dict(record)
        duplicate["order_id"] = "paper-duplicate"
        payload = json.dumps({"mode": "paper", "orders": [record, duplicate]})
        self.path.write_text(payload, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate or empty"):
            PaperLedger(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), payload)

    def test_invalid_persisted_order_values_fail_closed(self):
        import json
        order = self.order()
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        payload["orders"][0]["filled_quantity"] = 3.0
        encoded = json.dumps(payload)
        self.path.write_text(encoded, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid paper ledger order values"):
            PaperLedger(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), encoded)


if __name__ == "__main__":
    unittest.main(verbosity=2)
