"""Fail-closed decision logic for reconciling an exchange order snapshot.

This module is deliberately side-effect free: it never submits, cancels, or retries
an order. Callers must persist the returned filled quantity before taking any
separate, explicitly authorized action.
"""
from __future__ import annotations

from live.exchanges import normalize_order_state


def decide_order_recovery(exchange: str, response: dict | None,
                          expected_quantity: float) -> dict:
    """Return a conservative recovery decision for one known order identifier.

    A missing, malformed, unknown, or quantity-mismatched snapshot is quarantined.
    No branch authorizes a replacement order. Partial fills are preserved and the
    unfilled remainder is surfaced for a separately controlled cancel/review.
    """
    try:
        expected = float(expected_quantity)
    except (TypeError, ValueError, OverflowError):
        expected = 0.0
    if expected <= 0 or expected != expected or expected in (float("inf"), float("-inf")):
        return {"decision": "quarantine", "reason": "invalid_expected_quantity",
                "retry_allowed": False, "state": None}
    if not isinstance(response, dict):
        return {"decision": "quarantine", "reason": "missing_or_invalid_snapshot",
                "retry_allowed": False, "state": None}

    try:
        state = normalize_order_state(exchange, response)
    except (TypeError, ValueError):
        return {"decision": "quarantine", "reason": "snapshot_could_not_be_normalized",
                "retry_allowed": False, "state": None}

    original = state.get("original_quantity")
    filled = state.get("filled_quantity")
    if original is None or filled is None:
        return {"decision": "quarantine", "reason": "snapshot_missing_quantity_fields",
                "retry_allowed": False, "state": state}

    tolerance = max(1e-12, expected * 1e-9)
    if abs(float(original) - expected) > tolerance:
        return {"decision": "quarantine", "reason": "original_quantity_mismatch",
                "retry_allowed": False, "state": state}
    if float(filled) < 0 or float(filled) > expected + tolerance:
        return {"decision": "quarantine", "reason": "filled_quantity_out_of_range",
                "retry_allowed": False, "state": state}

    status = state.get("status")
    remaining = max(0.0, expected - float(filled))
    common = {"retry_allowed": False, "filled_quantity": float(filled),
              "remaining_quantity": remaining, "state": state}

    if status == "filled":
        if remaining > tolerance:
            return {**common, "decision": "quarantine",
                    "reason": "filled_status_but_quantity_incomplete"}
        return {**common, "decision": "record_filled",
                "reason": "exchange_confirms_full_fill"}
    if status == "canceled":
        return {**common, "decision": "record_canceled",
                "reason": "exchange_confirms_canceled_order_keep_any_prior_fill"}
    if status == "partially_filled":
        return {**common, "decision": "preserve_partial_review_remainder",
                "reason": "partial_fill_must_be_recorded_before_remainder_handling"}
    if status == "open":
        return {**common, "decision": "wait_or_cancel_by_separate_policy",
                "reason": "order_still_open_do_not_submit_duplicate"}
    return {**common, "decision": "quarantine",
            "reason": "unknown_or_nonterminal_exchange_state"}
