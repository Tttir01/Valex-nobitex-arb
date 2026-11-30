"""Run authenticated read-only account checks and report spendable fiat balances."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_DOWN
from urllib.request import Request, urlopen
import json

from live.account import WallexAccount, NobitexAccount
from live.balance_gate import free_balance, BalanceDataError


def _decimal(value) -> Decimal:
    try:
        return Decimal(str(value or "0"))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")


def _toman_text(value: Decimal) -> str:
    whole = int(value.quantize(Decimal("1"), rounding=ROUND_DOWN))
    return f"{whole:,}"


def _wallex_toman(balances: dict) -> Decimal:
    row = balances.get("TMN") or balances.get("IRT") or {}
    if not isinstance(row, dict):
        return Decimal("0")
    total = _decimal(row.get("value", row.get("balance", "0")))
    locked = _decimal(row.get("locked", "0"))
    return max(Decimal("0"), total - locked)


def _nobitex_toman(wallets: list[dict]) -> Decimal:
    # Nobitex fiat wallet values are in Rials; convert to Toman.
    rial_total = Decimal("0")
    for row in wallets:
        if str(row.get("currency", "")).lower() in ("rls", "irt", "toman", "tmn"):
            rial_total += _decimal(row.get("activeBalance", row.get("balance", "0")))
    return max(Decimal("0"), rial_total / Decimal("10"))


def _wallex_fiat_market_minimums() -> list[tuple[str, Decimal]]:
    """Read public Wallex market rules; never sends an authenticated request."""
    req = Request("https://api.wallex.ir/v1/markets",
                  headers={"Accept": "application/json", "User-Agent": "ArbReadOnly/1.0"})
    with urlopen(req, timeout=12) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise RuntimeError("Wallex market catalogue unavailable")
    rows = (payload.get("result") or {}).get("symbols") or {}
    found = []
    iterable = rows.items() if isinstance(rows, dict) else (
        ((str(x.get("symbol", "")), x) for x in rows if isinstance(x, dict))
        if isinstance(rows, list) else []
    )
    for symbol, row in iterable:
        if not isinstance(row, dict):
            continue
        quote = str(row.get("quoteAsset", "")).upper()
        if quote in ("TMN", "IRT") and row.get("active") is not False and row.get("isClosed") is not True:
            minimum = _decimal(row.get("minNotional"))
            if minimum > 0:
                found.append((str(symbol), minimum))
    return sorted(found)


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


def check_wallex() -> tuple[bool, Decimal]:
    print("\\n=== WALLEX (READ ONLY) ===")
    try:
        client = WallexAccount()
        balances = client.balances()
        orders = client.open_orders()
        assets = _asset_names(balances)
        toman = _wallex_toman(balances)
        print(f"Authenticated balances: OK ({len(assets)} assets; detailed holdings hidden)")
        print("Wallex balance field schema: " + ", ".join(sorted({str(k) for v in balances.values() if isinstance(v, dict) for k in v.keys()})))
        print(f"Spendable Toman: {_toman_text(toman)} Toman")
        print(f"Asset symbols returned (all): {', '.join(sorted(assets)) or 'none'}")
        print("Wallet balance-field availability by asset (values hidden):")
        for asset, row in sorted(balances.items()):
            if isinstance(row, dict):
                fields = [k for k in ("availableBalance", "available", "value", "balance", "locked") if k in row]
                print(f"  {str(asset).upper()}: {','.join(fields) or 'unrecognized'}")
        for symbol in ("USDT", "USDC", "BTC", "ETH", "RLS", "IRT", "TMN"):
            print(f"{symbol} wallet entry: {'present' if symbol in assets else 'not returned'}")
        print(f"Open orders: {len(orders)}")
        print("Wallex authenticated read-only check: OK")
        return True, toman
    except Exception as exc:
        print(f"Wallex check FAILED: {type(exc).__name__}")
        return False, Decimal("0")


def check_nobitex() -> tuple[bool, Decimal]:
    print("\\n=== NOBITEX (READ ONLY) ===")
    try:
        client = NobitexAccount()
        wallets = client.balances()
        orders = client.open_orders()
        assets = _asset_names(wallets)
        toman = _nobitex_toman(wallets)
        print(f"Authenticated wallet response: OK ({len(wallets)} wallet entries; detailed holdings hidden)")
        print("Nobitex wallet row schema: " + " | ".join(sorted({str(k) for row in wallets for k in row.keys()})))
        print("Nobitex wallet types: " + ", ".join(sorted({str(row.get("wallet_type", "unknown")) for row in wallets})))
        print(f"Spendable Toman: {_toman_text(toman)} Toman")
        print(f"Asset symbols returned (all): {', '.join(sorted(assets)) or 'none'}")
        print("Wallet balance-field availability by asset (values hidden):")
        for row in sorted(wallets, key=lambda x: str(x.get("currency", ""))):
            currency = str(row.get("currency", "unknown")).upper()
            fields = [k for k in ("activeBalance", "balance", "blocked", "blockedBalance", "rialBalance") if k in row]
            print(f"  {currency}: {','.join(fields) or 'unrecognized'}")
        print(f"USDT asset entry: {'present' if 'USDT' in assets else 'not returned'}")
        print(f"Open orders: {len(orders)}")
        print("Nobitex authenticated read-only check: OK")
        return True, toman
    except Exception as exc:
        print(f"Nobitex check FAILED: {type(exc).__name__}")
        return False, Decimal("0")



def _positive_asset_symbols(exchange: str, balances) -> set[str]:
    """Return symbols with strictly positive spendable balances; never print amounts."""
    symbols = set()
    if exchange == "wallex" and isinstance(balances, dict):
        candidates = [str(asset).upper() for asset in balances]
    elif exchange == "nobitex" and isinstance(balances, list):
        candidates = sorted({
            str(row.get("currency", "")).upper()
            for row in balances if isinstance(row, dict) and row.get("currency")
        })
    else:
        return symbols
    for asset in candidates:
        if asset in {"RLS", "IRT", "TMN"}:
            continue
        try:
            if free_balance(exchange, balances, asset) > 0:
                symbols.add(asset)
        except (BalanceDataError, ArithmeticError, TypeError, ValueError):
            continue
    return symbols




def check_nobitex_currency_balances() -> None:
    """Probe documented read-only per-currency endpoint; report status only."""
    print("\\n=== NOBITEX PER-CURRENCY READ-ONLY PROBES ===")
    client = NobitexAccount()
    positive = []
    for asset in ("doge", "btc", "eth", "usdt", "usdc", "xrp"):
        try:
            result = client.wallet_balance(asset)
            amount = _decimal(result.get("balance"))
            if amount > 0:
                positive.append(asset.upper())
                status = "positive"
            else:
                status = "zero"
            print(f"{asset.upper()}: {status}")
        except Exception as exc:
            print(f"{asset.upper()}: unavailable ({type(exc).__name__})")
    print("Currencies with positive API balance: " + (", ".join(positive) if positive else "none"))
    print("Balance values are hidden; this probe does not infer spendable amount when blocked fields are unavailable.")


def main() -> int:
    wallex_ok, wallex_toman = check_wallex()
    nobitex_ok, nobitex_toman = check_nobitex()
    if nobitex_ok:
        try:
            check_nobitex_currency_balances()
        except Exception as exc:
            print(f"Nobitex per-currency probes unavailable: {type(exc).__name__}")
    print("\\n=== FIAT BUYING POWER (READ ONLY) ===")
    if wallex_ok and nobitex_ok:
        print(f"Combined spendable Toman: {_toman_text(wallex_toman + nobitex_toman)} Toman")
        try:
            mins = _wallex_fiat_market_minimums()
            if mins:
                print("Wallex active Toman-market minimum notional (first 10):")
                for symbol, minimum in mins[:10]:
                    print(f"  {symbol}: {_toman_text(minimum)} Toman")
            else:
                print("Wallex Toman-market minimums: not published in market response")
        except Exception as exc:
            print(f"Wallex market minimum lookup unavailable: {type(exc).__name__}")
        print("Nobitex public market stats do not provide a per-market minimum order value.")
    if wallex_ok and nobitex_ok:
        wallex_assets = _positive_asset_symbols("wallex", WallexAccount().balances())
        nobitex_assets = _positive_asset_symbols("nobitex", NobitexAccount().balances())
        common_assets = sorted(wallex_assets & nobitex_assets)
        print("\\n=== POSITIVE FREE CRYPTO BALANCES (SYMBOLS ONLY) ===")
        print(f"Wallex positive crypto assets: {len(wallex_assets)}")
        print(f"Nobitex positive crypto assets: {len(nobitex_assets)}")
        print("Positive on BOTH exchanges: " + (", ".join(common_assets) if common_assets else "none"))
        print("No holdings quantities or credential data are displayed.")
    print("\\n=== SUMMARY ===")
    print(f"Wallex: {'OK' if wallex_ok else 'FAILED'}")
    print(f"Nobitex: {'OK' if nobitex_ok else 'FAILED'}")
    print("READ ONLY: no orders created, changed, or canceled; no withdrawals or transfers.")
    return 0 if wallex_ok and nobitex_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
