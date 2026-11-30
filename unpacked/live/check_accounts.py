"""Run authenticated read-only balance and open-order checks."""
from __future__ import annotations

import json
import logging
from live.account import WallexAccount, NobitexAccount, AccountAPIError

logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")


def main() -> int:
    errors = 0
    for name, client in (("WALLEX", WallexAccount()), ("NOBITEX", NobitexAccount())):
        print(f"\n=== {name} (READ ONLY) ===")
        try:
            balances = client.balances()
            print("Balances:")
            if isinstance(balances, dict):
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
            else:
                for row in balances:
                    if not isinstance(row, dict):
                        continue
                    asset = row.get("currency", "?").upper()
                    total = row.get("balance", "0")
                    locked = row.get("blockedBalance", "0")
                    free = row.get("activeBalance", "unknown")
                    print(f"  {asset}: total={total} free={free} locked={locked}")

            orders = client.open_orders()
            print(f"Open orders: {len(orders)}")
            for order in orders:
                print("  " + json.dumps(order, ensure_ascii=False, sort_keys=True))
        except (AccountAPIError, Exception) as exc:
            errors += 1
            print(f"CONNECTION FAILED: {type(exc).__name__}: {exc}")
    print("\nNo orders were created, changed, or canceled.")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
