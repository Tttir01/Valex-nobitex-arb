"""Manual, read-only credential and configured quote-budget check.

Only asset codes and boolean budget eligibility are printed. No amounts, API
credentials, signatures, wallet IDs, or order details are exposed.
No order mutation endpoints are called.
"""
from __future__ import annotations
import json
import sys
from decimal import Decimal

from live.account import WallexAccount, NobitexAccount
from live.balance_gate import free_balance, BalanceDataError
from config import TRADE_AMOUNT_TOMAN, TRADE_AMOUNT_USDT, FEE_BUY

results = {}


def check(name, fn):
    try:
        data = fn()
        results[name] = {"ok": True, **data}
    except Exception as exc:
        results[name] = {
            "ok": False,
            "error_type": type(exc).__name__,
            "message": str(exc)[:180],
        }


def quote_budget_checks(exchange, balances):
    """Report only whether configured quote budgets are covered; never log amounts."""
    checks = {}
    for asset, configured_amount in (
        ("TMN", TRADE_AMOUNT_TOMAN),
        ("USDT", TRADE_AMOUNT_USDT),
    ):
        try:
            available = free_balance(exchange, balances, asset)
            required = Decimal(str(configured_amount)) * (Decimal("1") + Decimal(str(FEE_BUY)))
            checks[asset] = {
                "sufficient_for_configured_buy": available >= required,
                "configured_order_amount": str(configured_amount),
            }
        except (BalanceDataError, ValueError, TypeError):
            checks[asset] = {
                "sufficient_for_configured_buy": False,
                "configured_order_amount": str(configured_amount),
                "balance_readable": False,
            }
    return checks


def wallex():
    client = WallexAccount()
    balances = client.balances()
    orders = client.open_orders()
    positive, unknown = [], 0
    for asset in balances:
        try:
            if free_balance("wallex", balances, str(asset)) > 0:
                positive.append(str(asset).upper())
        except (BalanceDataError, ValueError, TypeError):
            unknown += 1
    return {
        "positive_free_asset_codes": sorted(set(positive)),
        "unrecognized_balance_rows": unknown,
        "open_orders_count": len(orders),
        "quote_budget_checks": quote_budget_checks("wallex", balances),
    }


def nobitex():
    client = NobitexAccount()
    wallets = client.balances()
    orders = client.open_orders()
    positive, unknown = [], 0
    for row in wallets:
        if not isinstance(row, dict) or not row.get("currency"):
            unknown += 1
            continue
        asset = str(row["currency"]).upper()
        try:
            if free_balance("nobitex", wallets, asset) > 0:
                positive.append(asset)
        except (BalanceDataError, ValueError, TypeError):
            unknown += 1
    return {
        "positive_free_asset_codes": sorted(set(positive)),
        "wallet_rows": len(wallets),
        "unrecognized_balance_rows": unknown,
        "open_orders_count": len(orders),
        "quote_budget_checks": quote_budget_checks("nobitex", wallets),
    }


check("wallex_readonly", wallex)
check("nobitex_readonly", nobitex)
print(json.dumps(results, ensure_ascii=False, indent=2))
if not all(row.get("ok") for row in results.values()):
    sys.exit(1)
