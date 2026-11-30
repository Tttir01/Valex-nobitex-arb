"""
Live arbitrage cycle:
  1. Fetch order books from both exchanges (public).
  2. Find shared symbols & compute estimated net profit.
  3. Gate through RiskManager.
  4. Place limit BUY on cheaper exchange.
  5. Wait for fill (poll get_order).
  6. Place limit SELL on the other exchange at target price.
  7. Wait for sell fill.
  8. Record P&L, update risk state, log.

Default mode is PAPER. Pass --live to actually place orders.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Optional

from live.exchanges import WallexClient, NobitexClient, OrderResult
from live.risk import RiskManager
from config import (
    SCAN_INTERVAL,
    MIN_PROFIT_PCT,
    FEE_BUY,
    FEE_SELL,
    SLIPPAGE_BPS,
    TRANSFER_COST,
    PAPER_MODE,
)

log = logging.getLogger("live.cycle")


@dataclass
class ArbitrageOpportunity:
    symbol: str
    buy_exchange: str      # "wallex" | "nobitex"
    sell_exchange: str
    buy_price: float
    sell_price: float
    estimated_net_profit_pct: float


def _top_of_book(depth: dict) -> tuple[float, float]:
    """Return (best_bid, best_ask) from a depth response.
    Handles both Wallex ({bids:[], asks:[]}) and Nobitex ({bids:[], asks:[]}).
    """
    bids = depth.get("bids", [])
    asks = depth.get("asks", [])
    best_bid = float(bids[0][0]) if bids else 0.0
    best_ask = float(asks[0][0]) if asks else 0.0
    return best_bid, best_ask


def scan_opportunities(wallex: WallexClient, nobitex: NobitexClient,
                       symbols: list[str]) -> list[ArbitrageOpportunity]:
    """Scan shared symbols for cross-exchange spread above threshold."""
    opps: list[ArbitrageOpportunity] = []
    for sym in symbols:
        try:
            d_wal = wallex.get_depth(sym)
            d_nob = nobitex.get_depth(sym)
        except Exception as exc:
            log.warning("depth fetch failed for %s: %s", sym, exc)
            continue

        w_bid, w_ask = _top_of_book(d_wal)
        n_bid, n_ask = _top_of_book(d_nob)

        # Scenario A: buy on Wallex (ask), sell on Nobitex (bid)
        net_a = (n_bid - w_ask) / w_ask * 100
        fees = (FEE_BUY + FEE_SELL) * 100
        slip = SLIPPAGE_BPS / 10000 * 100
        net_a_pct = net_a - fees - slip - (TRANSFER_COST * 100)
        if net_a_pct >= MIN_PROFIT_PCT:
            opps.append(ArbitrageOpportunity(
                symbol=sym, buy_exchange="wallex", sell_exchange="nobitex",
                buy_price=w_ask, sell_price=n_bid,
                estimated_net_profit_pct=net_a_pct,
            ))

        # Scenario B: buy on Nobitex, sell on Wallex
        net_b = (w_bid - n_ask) / n_ask * 100
        net_b_pct = net_b - fees - slip - (TRANSFER_COST * 100)
        if net_b_pct >= MIN_PROFIT_PCT:
            opps.append(ArbitrageOpportunity(
                symbol=sym, buy_exchange="nobitex", sell_exchange="wallex",
                buy_price=n_ask, sell_price=w_bid,
                estimated_net_profit_pct=net_b_pct,
            ))

    opps.sort(key=lambda o: o.estimated_net_profit_pct, reverse=True)
    return opps


def _poll_fill(client, order_id: str, timeout_s: int = 300,
               poll_s: int = 3) -> bool:
    """Poll get_order until status is 'filled' or timeout."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        info = client.get_order(order_id)
        status = ""
        if isinstance(info, dict):
            status = str(info.get("status", "")).lower()
        if status in ("filled", "done", "2"):
            return True
        if status in ("cancelled", "rejected", "3"):
            return False
        time.sleep(poll_s)
    return False  # timeout → caller should cancel


def execute_cycle(opp: ArbitrageOpportunity, amount_base: float,
                  live: bool = False) -> dict:
    """
    Execute one arbitrage: buy on cheaper, sell on pricier.
    Returns a summary dict.
    """
    wallex = WallexClient()
    nobitex = NobitexClient()
    risk = RiskManager()

    can, reason = risk.can_trade()
    if not can:
        return {"executed": False, "reason": reason}

    buy_ex = wallex if opp.buy_exchange == "wallex" else nobitex
    sell_ex = wallex if opp.sell_exchange == "wallex" else nobitex
    buy_name = opp.buy_exchange
    sell_name = opp.sell_exchange

    log.info("CROSS %s  buy@%s %.4f  sell@%s %.4f  est_net %.2f%%",
             opp.symbol, buy_name, opp.buy_price,
             sell_name, opp.sell_price, opp.estimated_net_profit_pct)

    # ── PAPER: just log ─────────────────────────────────────────────────
    if not live:
        log.info("[PAPER] would BUY %s %s @ %.4f on %s",