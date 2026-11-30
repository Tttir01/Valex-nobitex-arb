"""Offline tests for conservative exchange-order recovery decisions."""
import unittest

from live.order_recovery import (decide_order_recovery, decide_paired_order_recovery,
                                 read_only_open_order_guard)


class OrderRecoveryDecisionTests(unittest.TestCase):
    def test_wallex_full_fill_is_recorded_without_retry(self):
        result = decide_order_recovery("wallex", {"result": {
            "status": "FILLED", "origQty": "2", "executedQty": "2",
            "executedPrice": "100"
        }}, 2)
        self.assertEqual(result["decision"], "record_filled")
        self.assertFalse(result["retry_allowed"])
        self.assertEqual(result["filled_quantity"], 2)

    def test_partial_fill_preserves_filled_and_remaining_quantities(self):
        result = decide_order_recovery("wallex", {"result": {
            "status": "NEW", "origQty": "2", "executedQty": "0.75"
        }}, 2)
        self.assertEqual(result["decision"], "preserve_partial_review_remainder")
        self.assertEqual(result["filled_quantity"], 0.75)
        self.assertEqual(result["remaining_quantity"], 1.25)
        self.assertFalse(result["retry_allowed"])

    def test_canceled_order_keeps_previous_partial_fill(self):
        result = decide_order_recovery("nobitex", {"order": {
            "status": "Canceled", "amount": "3", "matchedAmount": "1.2",
            "unmatchedAmount": "1.8"
        }}, 3)
        self.assertEqual(result["decision"], "record_canceled")
        self.assertEqual(result["filled_quantity"], 1.2)
        self.assertEqual(result["remaining_quantity"], 1.8)
        self.assertFalse(result["retry_allowed"])

    def test_open_order_is_not_retried(self):
        result = decide_order_recovery("wallex", {"result": {
            "status": "NEW", "origQty": "1", "executedQty": "0"
        }}, 1)
        self.assertEqual(result["decision"], "wait_or_cancel_by_separate_policy")
        self.assertFalse(result["retry_allowed"])

    def test_unknown_state_is_quarantined(self):
        result = decide_order_recovery("nobitex", {"order": {
            "status": "FutureStatus", "amount": "1", "matchedAmount": "0"
        }}, 1)
        self.assertEqual(result["decision"], "quarantine")
        self.assertFalse(result["retry_allowed"])

    def test_missing_snapshot_is_quarantined(self):
        result = decide_order_recovery("wallex", None, 1)
        self.assertEqual(result["decision"], "quarantine")
        self.assertEqual(result["reason"], "missing_or_invalid_snapshot")

    def test_quantity_mismatch_is_quarantined(self):
        result = decide_order_recovery("wallex", {"result": {
            "status": "NEW", "origQty": "0.9", "executedQty": "0"
        }}, 1)
        self.assertEqual(result["decision"], "quarantine")
        self.assertEqual(result["reason"], "original_quantity_mismatch")


    def test_open_order_guard_allows_only_when_both_lists_are_empty(self):
        class Account:
            def __init__(self, orders):
                self.orders = orders
            def open_orders(self):
                return self.orders
        result = read_only_open_order_guard(Account([]), Account([]))
        self.assertTrue(result["safe_to_proceed"])
        self.assertEqual(result["reason"], "no_open_orders")

    def test_open_order_guard_blocks_when_either_exchange_has_open_order(self):
        class Account:
            def __init__(self, orders):
                self.orders = orders
            def open_orders(self):
                return self.orders
        result = read_only_open_order_guard(Account([{"id": 12}]), Account([]))
        self.assertFalse(result["safe_to_proceed"])
        self.assertEqual(result["reason"], "unresolved_open_orders_present")
        self.assertEqual(result["wallex_open"], 1)

    def test_open_order_guard_fails_closed_on_api_error(self):
        class BrokenAccount:
            def open_orders(self):
                raise TimeoutError("offline")
        class EmptyAccount:
            def open_orders(self):
                return []
        result = read_only_open_order_guard(BrokenAccount(), EmptyAccount())
        self.assertFalse(result["safe_to_proceed"])
        self.assertTrue(result["reason"].startswith("open_orders_lookup_failed:"))

    def test_filled_status_with_incomplete_quantity_is_quarantined(self):
        result = decide_order_recovery("wallex", {"result": {
            "status": "FILLED", "origQty": "2", "executedQty": "1.5"
        }}, 2)
        self.assertEqual(result["decision"], "quarantine")
        self.assertEqual(result["reason"], "filled_status_but_quantity_incomplete")


    def test_paired_recovery_reports_complete_only_when_both_legs_filled(self):
        result = decide_paired_order_recovery(
            "wallex", {"result": {"status": "FILLED", "origQty": "2", "executedQty": "2"}},
            2,
            "nobitex", {"order": {"status": "Done", "amount": "2", "matchedAmount": "2"}},
            2,
        )
        self.assertEqual(result["decision"], "paired_complete")
        self.assertEqual(result["unhedged_quantity"], 0.0)
        self.assertFalse(result["retry_allowed"])

    def test_paired_recovery_detects_buy_fill_without_sell_fill(self):
        result = decide_paired_order_recovery(
            "wallex", {"result": {"status": "FILLED", "origQty": "2", "executedQty": "2"}},
            2,
            "nobitex", {"order": {"status": "Canceled", "amount": "2", "matchedAmount": "0"}},
            2,
        )
        self.assertEqual(result["decision"], "unhedged_exposure")
        self.assertEqual(result["unhedged_quantity"], 2.0)
        self.assertFalse(result["retry_allowed"])

    def test_paired_recovery_preserves_equal_partial_fills_for_review(self):
        result = decide_paired_order_recovery(
            "wallex", {"result": {"status": "NEW", "origQty": "2", "executedQty": "0.5"}},
            2,
            "nobitex", {"order": {"status": "Active", "amount": "2",
                                    "matchedAmount": "0.5", "unmatchedAmount": "1.5"}},
            2,
        )
        self.assertEqual(result["decision"], "paired_open_review")
        self.assertEqual(result["unhedged_quantity"], 0.0)
        self.assertEqual(result["buy"]["remaining_quantity"], 1.5)
        self.assertEqual(result["sell"]["remaining_quantity"], 1.5)
        self.assertFalse(result["retry_allowed"])

    def test_paired_recovery_quarantines_unknown_leg(self):
        result = decide_paired_order_recovery(
            "wallex", {"result": {"status": "FILLED", "origQty": "1", "executedQty": "1"}},
            1,
            "nobitex", {"order": {"status": "UnknownNewState", "amount": "1",
                                    "matchedAmount": "0"}},
            1,
        )
        self.assertEqual(result["decision"], "quarantine")
        self.assertIsNone(result["unhedged_quantity"])
        self.assertFalse(result["retry_allowed"])

    def test_paired_recovery_detects_sell_fill_exceeding_buy_fill(self):
        result = decide_paired_order_recovery(
            "wallex", {"result": {"status": "CANCELED", "origQty": "2", "executedQty": "0.25"}},
            2,
            "nobitex", {"order": {"status": "Active", "amount": "2", "matchedAmount": "1", "unmatchedAmount": "1"}},
            2,
        )
        self.assertEqual(result["decision"], "unhedged_exposure")
        self.assertEqual(result["unhedged_quantity"], -0.75)


if __name__ == "__main__":
    unittest.main(verbosity=2)
