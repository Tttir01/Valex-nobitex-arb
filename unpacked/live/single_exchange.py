"""Single-exchange triangular arbitrage discovery (read-only, top-of-book conservative).

Only cycles that start and finish in TMN are emitted. No orders are placed.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations
from typing import Any

from live.cycle import _book_levels, _level_price_qty, _nobitex_rial_book_to_toman, _unwrap_depth
from config import FEE_BUY, FEE_SELL, MIN_PROFIT_PCT


@dataclass(frozen=True)
class Triangle:
    exchange: str
    path: tuple[str, str, str, str]
    markets: tuple[str, str, str]
    start_toman: float
    final_toman: float
    net_profit_toman: float
    net_profit_pct: float


_QUOTES = ("USDT", "TMN", "BTC", "ETH", "USDC", "BNB", "TRX", "XRP", "ADA", "DOGE", "TON", "SOL")


def _split_market(symbol: str) -> tuple[str, str] | None:
    value = str(symbol).upper().replace("-", "").replace("_", "")
    for quote in sorted(_QUOTES, key=len, reverse=True):
        if value.endswith(quote) and len(value) > len(quote):
            return value[:-len(quote)], quote
    return None


def _levels(book: dict, side: str) -> list[tuple[float, float]]:
    raw = _book_levels(book, side) or _book_levels(book, side[:-1])
    result = []
    for item in raw:
        price, qty = _level_price_qty(item)
        if price > 0 and qty > 0:
            result.append((price, qty))
    return result


def _convert(amount: float, source: str, target: str, market: str,
             book: dict, fee_buy: float, fee_sell: float) -> float | None:
    pair = _split_market(market)
    if pair is None:
        return None
    base, quote = pair
    bids, asks = _levels(book, "bids"), _levels(book, "asks")
    # Quote -> base: buy base against asks. Use only top level; never extrapolate.
    if source == quote and target == base:
        if not asks:
            return None
        price, qty = min(asks, key=lambda x: x[0])
        spend = min(amount, price * qty)
        if spend <= 0:
            return None
        return (spend / price) * (1.0 - fee_buy) if spend >= amount * 0.999999 else None
    # Base -> quote: sell base into bids.
    if source == base and target == quote:
        if not bids:
            return None
        price, qty = max(bids, key=lambda x: x[0])
        if amount > qty * (1.0 + 1e-12):
            return None
        return amount * price * (1.0 - fee_sell)
    return None


def find_toman_triangles(exchange: str, books: dict[str, dict], start_toman: float,
                         fee_buy: float = FEE_BUY, fee_sell: float = FEE_SELL,
                         min_profit_pct: float = MIN_PROFIT_PCT,
                         max_results: int = 50) -> list[Triangle]:
    """Enumerate 3-market, 3-distinct-asset cycles beginning/ending in Toman.

    Uses executable top-level quantities only and charges a fee on every leg.
    """
    if start_toman <= 0:
        raise ValueError("start_toman must be positive")
    parsed = {symbol: _split_market(symbol) for symbol in books}
    markets = [s for s, pair in parsed.items() if pair and isinstance(books.get(s), dict)]
    results: list[Triangle] = []
    for first, second, third in permutations(markets, 3):
        p1, p2, p3 = parsed[first], parsed[second], parsed[third]
        assert p1 and p2 and p3
        # First leg must convert TMN into a different asset.
        if p1[1] != "TMN":
            continue
        asset1 = p1[0]
        if asset1 in ("TMN",):
            continue
        # Second leg must take asset1 to asset2.
        for asset2 in (p2[0], p2[1]):
            if asset2 in ("TMN", asset1):
                continue
            mid = _convert(start_toman, "TMN", asset1, first, books[first], fee_buy, fee_sell)
            if mid is None:
                continue
            mid2 = _convert(mid, asset1, asset2, second, books[second], fee_buy, fee_sell)
            if mid2 is None:
                continue
            final = _convert(mid2, asset2, "TMN", third, books[third], fee_buy, fee_sell)
            if final is None:
                continue
            pct = (final / start_toman - 1.0) * 100.0
            if pct >= min_profit_pct:
                results.append(Triangle(exchange, ("TMN", asset1, asset2, "TMN"),
                                         (first, second, third), start_toman, final,
                                         final - start_toman, pct))
    # Deduplicate cycles independent of traversal's duplicate second-asset choice.
    unique = {}
    for item in results:
        key = (item.path, item.markets)
        unique[key] = item
    return sorted(unique.values(), key=lambda x: x.net_profit_pct, reverse=True)[:max_results]


def scan_exchange_triangles(exchange: str, books: dict[str, dict], start_toman: float,
                            min_profit_pct: float = MIN_PROFIT_PCT) -> list[Triangle]:
    """Normalize Nobitex Rial-denominated books, then scan one venue independently."""
    normalized = books
    if exchange.lower() == "nobitex":
        normalized = {
            symbol: (_nobitex_rial_book_to_toman(book) if symbol.upper().endswith("TMN") else book)
            for symbol, book in books.items()
        }
    return find_toman_triangles(exchange, normalized, start_toman,
                                min_profit_pct=min_profit_pct)
