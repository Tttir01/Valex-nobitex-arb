"""Run read-only authenticated account checks without exposing balances in CI logs."""
from __future__ import annotations

from live.account import WallexAccount, NobitexAccount


def check_wallex() -> bool:
    print("\n=== WALLEX (READ ONLY) ===")
    try:
        client = WallexAccount()
        balances = client.balances()
        print(f"Balance assets returned: {len(balances)} (amounts hidden in CI logs)")
        print(f"Open orders: {len(client.open_orders())}")
        print("Wallex authenticated read-only check: OK")
        return True
    except Exception as exc:
        print(f"Wallex check FAILED: {type(exc).__name__}: {exc}")
        return False


def check_nobitex() -> bool:
    print("\n=== NOBITEX (READ ONLY) ===")
    try:
        client = NobitexAccount()
        wallets = client.balances()
        orders = client.open_orders()
        print(f"Authenticated wallet response: OK ({len(wallets)} wallet entries; amounts hidden in CI logs)")
        print(f"Open orders response: OK ({len(orders)} orders)")
        print("Nobitex authenticated read-only check: OK")
        return True
    except Exception as exc:
        print(f"Nobitex check FAILED: {type(exc).__name__}: {exc}")
        return False


def main() -> int:
    wallex_ok = check_wallex()
    nobitex_ok = check_nobitex()
    print("\n=== SUMMARY ===")
    print(f"Wallex: {'OK' if wallex_ok else 'FAILED'}")
    print(f"Nobitex: {'OK' if nobitex_ok else 'FAILED'}")
    print("READ ONLY: no orders created, changed, or canceled; no withdrawals or transfers.")
    return 0 if wallex_ok and nobitex_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

# Read-only account refresh trigger.
