"""Manual, read-only credential smoke test for both exchanges.

Prints connectivity, asset codes and open-order counts only; never prints balances,
API keys, signatures, wallet IDs, or order details. No order mutation endpoints.
"""
from __future__ import annotations
import json
import sys

from live.account import WallexAccount, NobitexAccount

results = {}

def check(name, fn):
    try:
        data = fn()
        results[name] = {"ok": True, **data}
    except Exception as exc:
        results[name] = {"ok": False, "error_type": type(exc).__name__, "message": str(exc)[:180]}

def wallex():
    client = WallexAccount()
    balances = client.balances()
    orders = client.open_orders()
    return {
        "asset_codes": sorted(str(k) for k in balances.keys()),
        "open_orders_count": len(orders),
    }

def nobitex():
    client = NobitexAccount()
    wallets = client.balances()
    orders = client.open_orders()
    assets = sorted({
        str(row.get("currency", "")).upper()
        for row in wallets if isinstance(row, dict) and row.get("currency")
    })
    return {
        "asset_codes": assets,
        "wallet_rows": len(wallets),
        "open_orders_count": len(orders),
    }

check("wallex_readonly", wallex)
check("nobitex_readonly", nobitex)
print(json.dumps(results, ensure_ascii=False, indent=2))
if not all(row.get("ok") for row in results.values()):
    sys.exit(1)
