"""Cross-exchange opportunity scanner. Execution remains paper-only by default."""
from __future__ import annotations
import logging
from dataclasses import dataclass
from typing import Any
from live.exchanges import WallexClient, NobitexClient
from live.risk import RiskManager
from config import MIN_PROFIT_PCT,FEE_BUY,FEE_SELL,SLIPPAGE_BPS,TRANSFER_COST,PAPER_MODE,ENABLE_LIVE_TRADING

log=logging.getLogger("live.cycle")

@dataclass
class ArbitrageOpportunity:
    symbol:str
    buy_exchange:str
    sell_exchange:str
    buy_price:float
    sell_price:float
    estimated_net_profit_pct:float

def _unwrap_depth(payload:Any)->dict:
    if not isinstance(payload,dict): return {}
    cur=payload
    for _ in range(4):
        if any(k in cur for k in ("bids","asks","bid","ask")): return cur
        nxt=cur.get("result",cur.get("data"))
        if isinstance(nxt,dict): cur=nxt
        else: break
    return cur if isinstance(cur,dict) else {}

def _price(level:Any)->float:
    try:
        if isinstance(level,dict):
            return float(level.get("price",level.get("rate",0)) or 0)
        if isinstance(level,(list,tuple)) and level:
            return float(level[0])
        return float(level)
    except (TypeError,ValueError,IndexError):
        return 0.0

def _top_of_book(depth:dict)->tuple[float,float]:
    d=_unwrap_depth(depth)
    bids=d.get("bids") or d.get("bid") or []
    asks=d.get("asks") or d.get("ask") or []
    # Some APIs return a single level as an object.
    if isinstance(bids,dict): bids=[bids]
    if isinstance(asks,dict): asks=[asks]
    bid=max((_price(x) for x in bids),default=0.0)
    ask=min((p for p in (_price(x) for x in asks) if p>0),default=0.0)
    if isinstance(bids,list) and bids:
        bid=max((_price(x) for x in bids),default=0.0)
    return bid,ask

def _net_pct(buy:float,sell:float)->float:
    if buy<=0 or sell<=0: return float("-inf")
    gross=(sell-buy)/buy*100.0
    fees=(FEE_BUY+FEE_SELL)*100.0
    slippage=max(0.0,SLIPPAGE_BPS)/100.0
    transfer=max(0.0,TRANSFER_COST)*100.0
    return gross-fees-slippage-transfer

def scan_opportunities(wallex:WallexClient,nobitex:NobitexClient,
                       symbols:list[str])->list[ArbitrageOpportunity]:
    opportunities=[]
    for symbol in symbols:
        try:
            wb,wa=_top_of_book(wallex.get_depth(symbol))
            nb,na=_top_of_book(nobitex.get_depth(symbol))
        except Exception as exc:
            log.warning("orderbook fetch failed for %s: %s",symbol,exc)
            continue
        if min(wb,wa,nb,na)<=0:
            log.warning("invalid/empty orderbook for %s; skipped (Wallex bid=%s ask=%s; Nobitex bid=%s ask=%s)", symbol, wb, wa, nb, na)
            continue
        wallex_spread=(wa-wb)/wb*100.0
        nobitex_spread=(na-nb)/nb*100.0
        log.info("BOOK %s | Wallex bid=%.10g ask=%.10g spread=%.4f%% | Nobitex bid=%.10g ask=%.10g spread=%.4f%%", symbol, wb, wa, wallex_spread, nb, na, nobitex_spread)
        directions = (
            ("wallex",wa,"nobitex",nb),
            ("nobitex",na,"wallex",wb),
        )
        for buy_ex,buy,sell_ex,sell in directions:
            gross=(sell-buy)/buy*100.0 if buy>0 else float("-inf")
            net=_net_pct(buy,sell)
            log.info("SPREAD %s buy=%s@%.10g sell=%s@%.10g gross=%.4f%% estimated_net=%.4f%% required=%.4f%%", symbol, buy_ex, buy, sell_ex, sell, gross, net, MIN_PROFIT_PCT)
            if net>=MIN_PROFIT_PCT:
                opportunities.append(ArbitrageOpportunity(
                    symbol=symbol,buy_exchange=buy_ex,sell_exchange=sell_ex,
                    buy_price=buy,sell_price=sell,estimated_net_profit_pct=net))
    return sorted(opportunities,key=lambda x:x.estimated_net_profit_pct,reverse=True)

def execute_opportunity(opp:ArbitrageOpportunity,live:bool=False,
                        risk:RiskManager|None=None,amount_usdt:float=0.0)->dict:
    """Fail closed: no private order is sent until both exchange APIs are verified."""
    risk=risk or RiskManager()
    allowed,reason=risk.can_trade()
    if not allowed:
        return {"executed":False,"error":reason}
    if live:
        return {"executed":False,"error":
                "LIVE_LOCKED: private order endpoints, signing, fills and balance reconciliation are not verified. No order sent."}
    return {"executed":False,"paper":True,"symbol":opp.symbol,
            "est_pct":opp.estimated_net_profit_pct,
            "buy_exchange":opp.buy_exchange,"sell_exchange":opp.sell_exchange,
            "buy_price":opp.buy_price,"sell_price":opp.sell_price,
            "amount_usdt":float(amount_usdt),
            "message":"PAPER ONLY — indicative spread; no order placed."}

# Compatibility with the previous helper name.
def execute_cycle(opp:ArbitrageOpportunity,amount_base:float,live:bool=False)->dict:
    return execute_opportunity(opp,live=live,amount_usdt=amount_base*opp.buy_price)
