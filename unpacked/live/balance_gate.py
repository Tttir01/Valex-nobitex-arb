"""Fail-closed balance checks and safe read-only balance diagnostics."""
from __future__ import annotations
import logging
from decimal import Decimal, InvalidOperation

from config import FEE_BUY

log = logging.getLogger("live.balance")


class BalanceDataError(ValueError):
    pass


def _d(value) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise BalanceDataError("unreadable balance field")
    if not result.is_finite() or result < 0:
        raise BalanceDataError("invalid balance value")
    return result


def _wallet_currency(asset: str, exchange: str) -> tuple[str, Decimal]:
    asset = asset.upper()
    if asset == "TMN":
        return (("TMN", Decimal("1")) if exchange == "wallex"
                else ("RLS", Decimal("10")))
    return (asset, Decimal("1"))


def _free_wallex(balances: dict, asset: str) -> Decimal:
    keys = [asset.upper()]
    if asset.upper() == "TMN":
        keys += ["IRT"]
    row = next((balances.get(k) for k in keys if k in balances), None)
    if not isinstance(row, dict):
        raise BalanceDataError(f"wallet {asset} missing")
    if "availableBalance" in row:
        return _d(row["availableBalance"])
    if "available" in row:
        return _d(row["available"])
    if "value" not in row and "balance" not in row:
        raise BalanceDataError(f"wallet {asset} has no recognized total")
    total = _d(row.get("value", row.get("balance")))
    locked = _d(row.get("locked", "0"))
    if locked > total:
        raise BalanceDataError(f"wallet {asset} locked exceeds total")
    return total - locked


def _free_nobitex(wallets: list, asset: str) -> Decimal:
    wanted = asset.lower()
    aliases = {"tmn": {"rls", "irt", "tmn"}, "rls": {"rls", "irt", "tmn"}}
    accepted = aliases.get(wanted, {wanted})
    rows = [r for r in wallets if isinstance(r, dict)
            and str(r.get("currency", "")).lower() in accepted]
    if not rows:
        raise BalanceDataError(f"wallet {asset} missing")
    total_free = Decimal("0")
    for row in rows:
        if "activeBalance" in row:
            free = _d(row["activeBalance"])
        elif "balance" in row and "blocked" in row:
            total, blocked = _d(row["balance"]), _d(row["blocked"])
            if blocked > total:
                raise BalanceDataError(f"wallet {asset} blocked exceeds total")
            free = total - blocked
        else:
            raise BalanceDataError(f"wallet {asset} has no recognized free-balance fields")
        total_free += free
    return total_free


def free_balance(exchange: str, balances, asset: str) -> Decimal:
    """Return free balance in quote units; unknown schemas fail closed."""
    key, scale = _wallet_currency(asset, exchange)
    if exchange == "wallex":
        return _free_wallex(balances, key) / scale
    if exchange == "nobitex":
        return _free_nobitex(balances, key) / scale
    raise BalanceDataError("unknown exchange")


def log_balance_snapshot(exchange: str, balances) -> int:
    """Log currency, free, and locked amounts only; never log raw account payloads."""
    rows = []
    if exchange == "wallex" and isinstance(balances, dict):
        rows = [(str(asset).upper(), row) for asset, row in balances.items()]
    elif exchange == "nobitex" and isinstance(balances, list):
        rows = [(str(row.get("currency", "")).upper(), row)
                for row in balances if isinstance(row, dict)]
    else:
        log.warning("BALANCE DIAGNOSTIC %s: unsupported response shape", exchange)
        return 0

    emitted = 0
    for asset, row in sorted(rows, key=lambda item: item[0]):
        if not asset or not asset.isalnum() or not isinstance(row, dict):
            continue
        try:
            normalized_asset = "TMN" if exchange == "nobitex" and asset in ("RLS", "IRT", "TMN") else asset
            free = free_balance(exchange, balances if exchange == "wallex" else [row], normalized_asset)
            locked_raw = row.get("locked", row.get("blocked", "0"))
            locked = _d(locked_raw)
            total_raw = row.get("value", row.get("balance"))
            total = _d(total_raw) if total_raw is not None else free + locked
            # Nobitex TMN wallets are denominated in Rial in the API.
            if exchange == "nobitex" and asset in ("RLS", "IRT", "TMN"):
                locked /= Decimal("10")
                total /= Decimal("10")
            unit = "TMN" if exchange == "nobitex" and asset in ("RLS", "IRT", "TMN") else asset
            # GitHub Actions logs and artifacts may be visible to repository readers.
            # Never publish exact wallet amounts; retain only asset/schema health.
            log.info("BALANCE SNAPSHOT | exchange=%s asset=%s unit=%s status=readable_schema",
                     exchange, asset, unit)
            emitted += 1
        except (BalanceDataError, TypeError, ValueError):
            log.info("BALANCE SNAPSHOT | exchange=%s asset=%s status=unknown_schema",
                     exchange, asset)
    log.info("BALANCE SNAPSHOT SUMMARY | exchange=%s currencies=%d", exchange, emitted)
    return emitted


def check_opportunity_balance(opp, wallex_balances: dict, nobitex_wallets: list,
                              quote_amount: float) -> tuple[bool, str]:
    """Require quote funds on the buy venue and pre-funded base on the sell venue."""
    if quote_amount <= 0 or opp.buy_price <= 0:
        return False, "invalid trade sizing"
    suffix = "TMN" if str(opp.symbol).upper().endswith("TMN") else "USDT"
    base = str(opp.symbol).upper()[:-len(suffix)]
    if not base:
        return False, "unknown base asset"
    quote = "TMN" if suffix == "TMN" else "USDT"
    buy_data = wallex_balances if opp.buy_exchange == "wallex" else nobitex_wallets
    sell_data = wallex_balances if opp.sell_exchange == "wallex" else nobitex_wallets
    required_quote = Decimal(str(quote_amount)) * (Decimal("1") + Decimal(str(FEE_BUY)))
    required_base = Decimal(str(quote_amount)) / Decimal(str(opp.buy_price))

    try:
        quote_free = free_balance(opp.buy_exchange, buy_data, quote)
    except (BalanceDataError, KeyError, TypeError, ValueError) as exc:
        return False, f"unknown/invalid wallet data: buy-side {quote} balance unavailable on {opp.buy_exchange}: {exc}"
    if quote_free < required_quote:
        return False, (
            f"insufficient {quote} on {opp.buy_exchange}: "
            f"free={quote_free:.8f}, required={required_quote:.8f}"
        )

    try:
        base_free = free_balance(opp.sell_exchange, sell_data, base)
    except (BalanceDataError, KeyError, TypeError, ValueError) as exc:
        if "missing" in str(exc).lower():
            return False, (
                f"unknown/invalid wallet data: missing pre-funded base asset {base} on {opp.sell_exchange}: "
                f"free=0, required≈{required_base:.10f}; "
                "cross-exchange arbitrage needs base inventory on the sell venue"
            )
        return False, f"unknown/invalid wallet data: sell-side {base} balance unavailable on {opp.sell_exchange}: {exc}"
    if base_free < required_base:
        return False, (
            f"insufficient {base} on {opp.sell_exchange} (pre-funded inventory): "
            f"free={base_free:.10f}, required≈{required_base:.10f}"
        )
    return True, (
        f"free balances sufficient: {quote}={quote_free:.8f}/{required_quote:.8f} "
        f"on {opp.buy_exchange}; {base}={base_free:.10f}/{required_base:.10f} "
        f"on {opp.sell_exchange}"
    )
