"""Run authenticated read-only account checks without exposing balances or secrets."""
from __future__ import annotations

from live.account import WallexAccount, NobitexAccount


def _asset_names(rows) -> set[str]:
    names = set()
    if isinstance(rows, dict):
        names.update(str(k).upper() for k in rows)
    elif isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict):
                currency = row.get("currency") or row.get("asset")
                if currency:
                    names.add(str(currency).upper())
    return names


def check_wallex() -> bool:
    print("\n=== WALLEX (READ ONLY) ===")
    try:
        client = WallexAccount()
        balances = client.balances()
        orders = client.open_orders()
        assets = _asset_names(balances)
        print(f"Authenticated balances: OK ({len(assets)} assets; amounts hidden)")
        print(f"USDT asset entry: {'present' if 'USDT' in assets else 'not returned'}")
        print(f"Open orders: {len(orders)}")
        print("Wallex authenticated read-only check: OK")
        return True
    except Exception as exc:
        # Exception messages can contain exchange response details; keep CI output minimal.
        print(f"Wallex check FAILED: {type(exc).__name__}")
        return False


def check_nobitex() -> bool:
    print("\n=== NOBITEX (READ ONLY) ===")
    try:
        client = NobitexAccount()
        wallets = client.balances()
        orders = client.open_orders()
        assets = _asset_names(wallets)
        print(f"Authenticated wallet response: OK ({len(wallets)} wallet entries; amounts hidden)")
        print(f"USDT asset entry: {'present' if 'USDT' in assets else 'not returned'}")
        print(f"Open orders: {len(orders)}")
        print("Nobitex authenticated read-only check: OK")
        return True
    except Exception as exc:
        print(f"Nobitex check FAILED: {type(exc).__name__}")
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
