"""Offline tests for conservative exchange-order recovery decisions."""
import unittest

from live.order_recovery import decide_order_recovery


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

    def test_filled_status_with_incomplete_quantity_is_quarantined(self):
        result = decide_order_recovery("wallex", {"result": {
            "status": "FILLED", "origQty": "2", "executedQty": "1.5"
        }}, 2)
        self.assertEqual(result["decision"], "quarantine")
        self.assertEqual(result["reason"], "filled_status_but_quantity_incomplete")


if __name__ == "__main__":
    unittest.main(verbosity=2)
