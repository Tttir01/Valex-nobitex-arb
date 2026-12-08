"""Read-only single-exchange triangular arbitrage discovery.

The scanner enumerates only connected three-market cycles that start and end
in Toman. It uses executable top-of-book quantities conservatively; no orders
are ever submitted from this module.
"""
from __future__ import annotations

from dataclasses import dataclass

from live.cycle import (
    _book_levels, _level_price_qty, _nobitex_rial_book_to_toman,
    _top_of_book, _valid_orderbook,
)
from config import FEE_BUY, FEE_SELL, MIN_PROFIT_PCT, SLIPPAGE_BPS


@dataclass(frozen=True)
class Triangle:
    exchange: str
    path: tuple[str, str, str, str]
    markets: tuple[str, str, str]
    start_toman: float
    final_toman: float
    net_profit_toman: float
    net_profit_pct: float


_QUOTES = ("USDT", "TMN", "USDC", "BTC", "ETH", "BNB", "TRX", "XRP",
           "ADA", "DOGE", "TON", "SOL", "DOT", "LTC", "BCH", "ETC",
           "AVAX", "MATIC", "SHIB", "DAI", "IRT", "RLS")


def _split_market(symbol: str) -> tuple[str, str] | None:
    value = str(symbol).upper().replace("-", "").replace("_", "")
    for quote in sorted(_QUOTES, key=len, reverse=True):
        if value.endswith(quote) and len(value) > len(quote):
            base = value[:-len(quote)]
            # Nobitex fiat aliases are normalized to TMN by its client.
            if quote in ("IRT", "RLS"):
                quote = "TMN"
            return base, quote
    return None


def _levels(book: dict, side: str) -> list[tuple[float, float]]:
    raw = _book_levels(book, side) or _book_levels(book, side[:-1])
    return [(p, q) for p, q in (_level_price_qty(x) for x in raw) if p > 0 and q > 0]


def _buy_base_with_quote(asks: list[tuple[float, float]], quote_amount: float) -> float | None:
    """Buy across ask levels; return acquired base before fee/slippage."""
    remaining = quote_amount
    acquired = 0.0
    for price, available in asks:
        take = min(available, remaining / price)
        if take <= 0:
            continue
        acquired += take
        remaining -= take * price
        if remaining <= max(1e-10, quote_amount * 1e-10):
            return acquired
    return None


def _sell_base_for_quote(bids: list[tuple[float, float]], base_amount: float) -> float | None:
    """Sell across bid levels; return quote proceeds before fee/slippage."""
    remaining = base_amount
    proceeds = 0.0
    for price, available in bids:
        take = min(available, remaining)
        if take <= 0:
            continue
        proceeds += take * price
        remaining -= take
        if remaining <= max(1e-12, base_amount * 1e-10):
            return proceeds
    return None


def _normalize_asset(asset: str) -> str:
    """Normalize common exchange currency aliases before matching market legs."""
    value = str(asset).upper().strip()
    return {"IRT": "TMN", "RLS": "TMN"}.get(value, value)


def _convert(amount: float, source: str, target: str, market: str, book: dict,
             fee_buy: float, fee_sell: float, slippage_bps: float) -> float | None:
    source, target = _normalize_asset(source), _normalize_asset(target)
    pair = _split_market(market)
    if pair is None or amount <= 0 or not isinstance(book, dict):
        return None
    base, quote = pair
    bids, asks = _levels(book, "bids"), _levels(book, "asks")
    slip = min(1.0, max(0.0, slippage_bps) / 10000.0)
    buy_fee = min(1.0, max(0.0, fee_buy))
    sell_fee = min(1.0, max(0.0, fee_sell))

    # Quote -> base: consume all required quote across asks, not only level one.
    if source == quote and target == base:
        acquired = _buy_base_with_quote(asks, amount)
        if acquired is None:
            return None
        return acquired * (1.0 - buy_fee) * (1.0 - slip)

    # Base -> quote: consume all required base across bids.
    if source == base and target == quote:
        proceeds = _sell_base_for_quote(bids, amount)
        if proceeds is None:
            return None
        return proceeds * (1.0 - sell_fee) * (1.0 - slip)
    return None


def _fees_for_market(market: str, fee_buy: float, fee_sell: float,
                     market_fee_rates: dict[str, float] | None) -> tuple[float, float]:
    """Return market-specific buy/sell fees, falling back to venue defaults."""
    pair = _split_market(market)
    quote = pair[1] if pair else ""
    if market_fee_rates and quote in market_fee_rates:
        rate = float(market_fee_rates[quote])
        if not 0 <= rate < 1:
            raise ValueError(f"invalid fee rate for {quote}")
        return rate, rate
    return fee_buy, fee_sell


def find_toman_triangles(exchange: str, books: dict[str, dict], start_toman: float,
                         fee_buy: float = FEE_BUY, fee_sell: float = FEE_SELL,
                         slippage_bps: float = SLIPPAGE_BPS,
                         min_profit_pct: float = MIN_PROFIT_PCT,
                         max_results: int = 50,
                         market_fee_rates: dict[str, float] | None = None) -> list[Triangle]:
    """Find connected 3-market cycles in O(V * degree²), not O(markets³)."""
    if start_toman <= 0:
        raise ValueError("start_toman must be positive")
    if max_results <= 0:
        return []

    parsed: dict[str, tuple[str, str]] = {}
    normalized_books: dict[str, dict] = {}
    adjacency: dict[str, list[str]] = {}
    for raw_symbol, book in books.items():
        symbol = str(raw_symbol).upper().replace("-", "").replace("_", "")
        pair = _split_market(symbol)
        if pair and isinstance(book, dict):
            # Never build a triangle from an empty, crossed, locked, or implausibly
            # wide order book. A single bad leg can create a spectacular false edge.
            bid, ask = _top_of_book(book)
            if not _valid_orderbook(bid, ask, max_spread_pct=2.0):
                continue
            parsed[symbol] = pair
            normalized_books[symbol] = book
            base, quote = pair
            adjacency.setdefault(base, []).append(symbol)
            adjacency.setdefault(quote, []).append(symbol)

    results: dict[tuple[tuple[str, ...], tuple[str, ...]], Triangle] = {}
    # First leg is deliberately a Toman-quoted market: start with Toman and buy base.
    for first in adjacency.get("TMN", []):
        base1, quote1 = parsed[first]
        if quote1 != "TMN" or base1 == "TMN":
            continue
        first_buy_fee, first_sell_fee = _fees_for_market(first, fee_buy, fee_sell, market_fee_rates)
        mid1 = _convert(start_toman, "TMN", base1, first, normalized_books[first],
                        first_buy_fee, first_sell_fee, slippage_bps)
        if mid1 is None:
            continue

        # Second market must connect base1 to a distinct intermediate asset.
        for second in adjacency.get(base1, []):
            if second == first:
                continue
            base2, quote2 = parsed[second]
            asset2 = quote2 if base2 == base1 else base2 if quote2 == base1 else None
            if not asset2 or asset2 in ("TMN", base1):
                continue
            second_buy_fee, second_sell_fee = _fees_for_market(second, fee_buy, fee_sell, market_fee_rates)
            mid2 = _convert(mid1, base1, asset2, second, normalized_books[second],
                            second_buy_fee, second_sell_fee, slippage_bps)
            if mid2 is None:
                continue

            # Third market must connect the intermediate asset back to Toman.
            for third in adjacency.get(asset2, []):
                if third in (first, second):
                    continue
                pair3 = parsed[third]
                if "TMN" not in pair3 or asset2 not in pair3:
                    continue
                third_buy_fee, third_sell_fee = _fees_for_market(third, fee_buy, fee_sell, market_fee_rates)
                final = _convert(mid2, asset2, "TMN", third, normalized_books[third],
                                 third_buy_fee, third_sell_fee, slippage_bps)
                if final is None:
                    continue
                pct = (final / start_toman - 1.0) * 100.0
                if pct < min_profit_pct:
                    continue
                item = Triangle(
                    exchange=exchange,
                    path=("TMN", base1, asset2, "TMN"),
                    markets=(first, second, third),
                    start_toman=start_toman,
                    final_toman=final,
                    net_profit_toman=final - start_toman,
                    net_profit_pct=pct,
                )
                results[(item.path, item.markets)] = item

    return sorted(results.values(),
                  key=lambda item: item.net_profit_pct, reverse=True)[:max_results]


def scan_exchange_triangles(exchange: str, books: dict[str, dict], start_toman: float,
                            min_profit_pct: float = MIN_PROFIT_PCT,
                            fee_buy: float = FEE_BUY, fee_sell: float = FEE_SELL,
                            slippage_bps: float = SLIPPAGE_BPS,
                            market_fee_rates: dict[str, float] | None = None) -> list[Triangle]:
    """Normalize Nobitex Rial-denominated Toman books, then scan one venue."""
    normalized = books
    if exchange.lower() == "nobitex":
        normalized = {
            symbol: (_nobitex_rial_book_to_toman(book)
                     if str(symbol).upper().endswith("TMN") else book)
            for symbol, book in books.items()
        }
    return find_toman_triangles(
        exchange, normalized, start_toman,
        fee_buy=fee_buy, fee_sell=fee_sell, slippage_bps=slippage_bps,
        min_profit_pct=min_profit_pct, market_fee_rates=market_fee_rates,
    )
