"""
Live arbitrage cycle:
  scan -> risk gate -> buy (cheaper) -> wait fill -> sell (pricier) -> P&L
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from live.exchanges import WallexClient, NobitexClient, OrderResult
from live.risk import RiskManager
from config import (
    MIN_PROFIT_PCT,
    FEE_BUY,
    FEE_SELL,
    SLIPPAGE_BPS,
    TRANSFER_COST,
    TRADE_AMOUNT_USDT,
    FILL_TIMEOUT_S,
)

log = logging.getLogger("live.cycle")


@dataclass
class Opportunity:
    symbol: str
    buy_exchange: str
    sell_exchange: str
    buy_price: float
    sell_price: float
    est_net_pct: float


def _top_of_book(depth: dict) -> tuple[float, float]:
    bids = depth.get("bids", [])
    asks = depth.get("asks", [])
    return (float(bids[0][0]) if bids else 0.0,
            float(asks[0][0]) if asks else 0.0)


def scan_opportunities(wallex: WallexClient, nobitex: NobitexClient,
                       symbols: list[str]) -> list[Opportunity]:
    opps: list[Opportunity] = []
    for sym in symbols:
        try:
            dw = wallex.get_depth(sym)
            dn = nobitex.get_depth(sym)
        except Exception as e:
            log.warning("depth %s: %s", sym, e)
            continue

        w_bid, w_ask = _top_of_book(dw)
        n_bid, n_ask = _top_of_book(dn)
        if w_ask <= 0 or n_bid <= 0:
            continue

        fees_pct = (FEE_BUY + FEE_SELL) * 100
        slip_pct = SLIPPAGE_BPS / 100.0
        transfer_pct = TRANSFER_COST * 100

        # A: buy Wallex ask -> sell Nobitex bid
        net_a = (n_bid - w_ask) / w_ask * 100 - fees_pct - slip_pct - transfer_pct
        if net_a >= MIN_PROFIT_PCT:
            opps.append(Opportunity(sym, "wallex", "nobitex",
                                   w_ask, n_bid, net_a))

        # B: buy Nobitex ask -> sell Wallex bid
        if n_ask > 0 and w_bid > 0:
            net_b = (w_bid - n_ask) / n_ask * 100 - fees_pct - slip_pct - transfer_pct
            if net_b >= MIN_PROFIT_PCT:
                opps.append(Opportunity(sym, "nobitex", "wallex",
                                       n_ask, w_bid, net_b))

    opps.sort(key=lambda o: o.est_net_pct, reverse=True)
    return opps


def _poll_fill(client, order_id: str,
               timeout_s: int = FILL_TIMEOUT_S,
               poll_s: int = 3) -> tuple[bool, str]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        info = client.get_order(order_id)
        status = str(info.get("status", "")).lower() if isinstance(info, dict) else ""
        if status in ("filled", "done", "2"):
            return True, status
        if status in ("cancelled", "canceled", "rejected", "3"):
            return False, status
        time.sleep(poll_s)
    return False, "timeout"


def execute_opportunity(opp: Opportunity, live: bool,
                        risk: RiskManager,
                        amount_usdt: float = TRADE_AMOUNT_USDT) -> dict:
    wallex = WallexClient()
    nobitex = NobitexClient()

    can, reason = risk.can_trade()
    if not can:
        log.info("SKIP %s: %s", opp.symbol, reason)
        return {"executed": False, "reason": reason}

    amount_base = amount_usdt / opp.buy_price
    log.info("%s  %s  BUY %s@%.6f  SELL %.6f@%s  est %+.2f%%  amt %.8f",
             "LIVE" if live else "PAPER",
             opp.symbol, opp.buy_exchange, opp.buy_price,
             opp.sell_price, opp.sell_exchange,
             opp.est_net_pct, amount_base)

    if not live:
        return {"executed": False, "paper": True,
                "symbol": opp.symbol, "est_pct": opp.est_net_pct}

    # ── LEG 1: BUY on cheaper exchange ─────────────────────────────────
    buy_client = wallex if opp.buy_exchange == "wallex" else nobitex
    risk.on_trade_opened()

    buy_res: OrderResult = buy_client.place_order(
        "buy", opp.symbol, opp.buy_price, amount_base)
    if not buy_res.ok:
        log.error("BUY failed on %s: %s", opp.buy_exchange, buy_res.error)
        risk.on_trade_closed(0)
        return {"executed": False, "error": f"buy: {buy_res.error}"}

    filled, status = _poll_fill(buy_client, buy_res.order_id or "")
    if not filled:
        if buy_res.order_id:
            buy_client.cancel_order(buy_res.order_id)
        log.warning("BUY fill timeout (%s) – cancelled", status)
        risk.on_trade_closed(0)
        return {"executed": False, "error": f"buy fill: {status}"}

    log.info("BUY filled on %s order %s", opp.buy_exchange, buy_res.order_id)

    # ── LEG 2: SELL on pricier exchange ───────────────────────────────
    sell_client = wallex if opp.sell_exchange == "wallex" else nobitex
    sell_res: OrderResult = sell_client.place_order(
        "sell", opp.symbol, opp.sell_price, amount_base)
    if not sell_res.ok:
        log.error("SELL failed on %s: %s", opp.sell_exchange, sell_res.error)
        risk.on_trade_closed(0)
        return {"executed": False, "error": f"sell: {sell_res.error}"}

    filled_s, status_s = _poll_fill(sell_client, sell_res.order_id or "")
    if not filled_s:
        if sell_res.order_id:
            sell_client.cancel_order(sell_res.order_id)
        log.warning("SELL fill timeout (%s) – cancelled", status_s)
        risk.on_trade_closed(0)
        return {"executed": False, "error": f"sell fill: {status_s}"}

    log.info("SELL filled on %s order %s", opp.sell_exchange, sell_res.order_id)

    # ── P&L ────────────────────────────────────────────────────────────
    gross = (opp.sell_price - opp.buy_price) * amount_base
    fees = gross * (FEE_BUY + FEE_SELL)
    transfer = TRANSFER_COST * amount_usdt
    pnl = gross - fees - transfer
    risk.on_trade_closed(pnl)

    return {
        "executed": True,
        "symbol": opp.symbol,
        "buy": f"{opp.buy_exchange}@{opp.buy_price}",
        "sell": f"{opp.sell_exchange}@{opp.sell_price}",
        "pnl": pnl,
        "buy_order": buy_res.order_id,
        "sell_order": sell_res.order_id,
    }