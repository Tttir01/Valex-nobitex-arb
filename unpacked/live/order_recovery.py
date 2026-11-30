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


def decide_paired_order_recovery(
    buy_exchange: str, buy_response: dict | None, buy_expected_quantity: float,
    sell_exchange: str, sell_response: dict | None, sell_expected_quantity: float,
) -> dict:
    """Reconcile both legs without side effects; surface any unmatched base exposure.

    The function never retries or cancels. A leg with an unknown snapshot is
    quarantined. Unequal confirmed fills are explicitly reported as unhedged
    exposure so an operator can choose a separately authorized recovery action.
    """
    buy = decide_order_recovery(buy_exchange, buy_response, buy_expected_quantity)
    sell = decide_order_recovery(sell_exchange, sell_response, sell_expected_quantity)
    if buy.get("decision") == "quarantine" or sell.get("decision") == "quarantine":
        return {
            "decision": "quarantine",
            "reason": "one_or_both_legs_unverifiable",
            "retry_allowed": False,
            "buy": buy,
            "sell": sell,
            "unhedged_quantity": None,
        }

    buy_filled = float(buy["filled_quantity"])
    sell_filled = float(sell["filled_quantity"])
    tolerance = max(1e-12, buy_filled * 1e-9, sell_filled * 1e-9)
    exposure = buy_filled - sell_filled
    if abs(exposure) > tolerance:
        return {
            "decision": "unhedged_exposure",
            "reason": "confirmed_base_fills_do_not_match",
            "retry_allowed": False,
            "buy": buy,
            "sell": sell,
            "unhedged_quantity": exposure,
        }

    if buy["decision"] == "record_filled" and sell["decision"] == "record_filled":
        decision, reason = "paired_complete", "both_legs_confirmed_fully_filled"
    elif buy["decision"] in ("record_canceled", "record_filled") and sell["decision"] in (
        "record_canceled", "record_filled"
    ):
        decision, reason = "paired_terminal_review", "both_legs_terminal_with_equal_confirmed_fills"
    else:
        decision, reason = "paired_open_review", "fills_match_but_one_or_both_legs_are_nonterminal"
    return {
        "decision": decision,
        "reason": reason,
        "retry_allowed": False,
        "buy": buy,
        "sell": sell,
        "unhedged_quantity": 0.0,
    }



def read_only_open_order_guard(wallex_account, nobitex_account) -> dict:
    """Fail closed when either venue reports an unresolved open order.

    Uses only the account adapters' read-only open_orders methods. It does not
    query by guessed identifiers, mutate orders, or authorize a retry.
    Any API/schema failure blocks downstream paper execution for that cycle.
    """
    try:
        wallex_orders = wallex_account.open_orders()
        nobitex_orders = nobitex_account.open_orders()
        if not isinstance(wallex_orders, list) or not isinstance(nobitex_orders, list):
            return {"safe_to_proceed": False, "reason": "invalid_open_orders_response",
                    "wallex_open": 0, "nobitex_open": 0}
    except Exception as exc:
        return {"safe_to_proceed": False,
                "reason": "open_orders_lookup_failed:" + type(exc).__name__,
                "wallex_open": 0, "nobitex_open": 0}

    wallex_count, nobitex_count = len(wallex_orders), len(nobitex_orders)
    if wallex_count or nobitex_count:
        return {"safe_to_proceed": False, "reason": "unresolved_open_orders_present",
                "wallex_open": wallex_count, "nobitex_open": nobitex_count}
    return {"safe_to_proceed": True, "reason": "no_open_orders",
            "wallex_open": 0, "nobitex_open": 0}
