"""Run the authenticated Wallex account check (read only)."""
from __future__ import annotations

from live.account import WallexAccount, AccountAPIError


def main() -> int:
    print("\n=== WALLEX (READ ONLY) ===")
    try:
        client = WallexAccount()
        balances = client.balances()
        print("Balances:")
        for asset, row in sorted(balances.items()):
            if not isinstance(row, dict):
                continue
            total = row.get("value", row.get("balance", "0"))
            locked = row.get("locked", row.get("blockedBalance", "0"))
            free = row.get("activeBalance")
            if free is None:
                try:
                    free = str(float(total or 0) - float(locked or 0))
                except (TypeError, ValueError):
                    free = "unknown"
            print(f"  {asset}: total={total} free={free} locked={locked}")
        orders = client.open_orders()
        print(f"Open orders: {len(orders)}")
        print("\nWallex read-only account check completed.")
        print("No orders were created, changed, or canceled.")
        return 0
    except Exception as exc:
        print(f"CONNECTION FAILED: {type(exc).__name__}: {exc}")
        print("No orders were created, changed, or canceled.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
