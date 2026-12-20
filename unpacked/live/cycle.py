"""Cross-exchange opportunity scanner. Execution remains paper-only by default."""
from __future__ import annotations
import logging
import math
import time
from dataclasses import dataclass
from typing import Any
from live.exchanges import WallexClient, NobitexClient, wallex_bulk_snapshot_is_eligible
from live.risk import RiskManager
from config import MIN_PROFIT_PCT,FEE_BUY,FEE_SELL,SLIPPAGE_BPS,TRANSFER_COST,PAPER_MODE,ENABLE_LIVE_TRADING,MAX_DAILY_LOSS_TOMAN,COOLDOWN_SECONDS

log=logging.getLogger("live.cycle")

# Keep cross-exchange Wallex activity validation aligned with the 180s
# single-exchange triangle freshness policy. Never relax freshness on cache data.
WALLEX_MAX_TRADE_AGE_SECONDS = 180

def _wallex_trade_age_is_fresh(age_seconds:float, max_age_seconds:int=WALLEX_MAX_TRADE_AGE_SECONDS)->bool:
    """Accept only plausible recent exchange trade timestamps."""
    try:
        age=float(age_seconds)
    except (TypeError,ValueError):
        return False
    return math.isfinite(age) and -30 <= age <= max_age_seconds

@dataclass
class ArbitrageOpportunity:
    symbol:str
    buy_exchange:str
    sell_exchange:str
    buy_price:float
    sell_price:float
    estimated_net_profit_pct:float
    estimated_net_profit_quote:float = 0.0
    quote_currency:str = "USDT"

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

def _nobitex_rial_book_to_toman(depth:dict)->dict:
    """Convert Nobitex IRT order-book prices (Rial) to Toman; quantities stay unchanged."""
    book=_unwrap_depth(depth)
    converted=dict(book)
    for side in ("bids","asks"):
        levels=book.get(side) or []
        if isinstance(levels,dict):
            levels=[levels]
        out=[]
        for level in levels if isinstance(levels,list) else []:
            if isinstance(level,(list,tuple)) and len(level)>=2:
                out.append([str(float(level[0])/10.0),level[1]])
            elif isinstance(level,dict):
                item=dict(level)
                key="price" if "price" in item else "rate"
                if key in item:
                    item[key]=str(float(item[key])/10.0)
                out.append(item)
        converted[side]=out
    return converted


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


def _book_diagnostic(depth:Any,limit:int=3)->dict:
    """Compact, public-data-only snapshot for diagnosing malformed order books."""
    book=_unwrap_depth(depth)
    def sample(side:str)->list:
        raw=book.get(side) or book.get(side[:-1]) or []
        if isinstance(raw,dict):
            raw=[raw]
        if not isinstance(raw,list):
            return [str(raw)[:120]]
        return [str(level)[:160] for level in raw[:limit]]
    return {
        "keys":sorted(str(k) for k in book.keys())[:30],
        "lastUpdate":book.get("lastUpdate"),
        "bids":sample("bids"),
        "asks":sample("asks"),
    }


def _orderbook_rejection_reason(bid:float,ask:float,max_spread_pct:float=20.0)->str|None:
    """Return a precise fail-closed reason for an unusable top-of-book quote."""
    if bid<=0 and ask<=0:
        return "empty_both_sides"
    if bid<=0:
        return "empty_bid"
    if ask<=0:
        return "empty_ask"
    if bid>=ask:
        return "locked_or_crossed"
    if max_spread_pct<=0:
        return "invalid_spread_limit"
    spread_pct=(ask-bid)/bid*100.0
    if not math.isfinite(spread_pct):
        return "non_finite_spread"
    if spread_pct>max_spread_pct:
        return "spread_over_limit"
    return None


def _valid_orderbook(bid:float,ask:float,max_spread_pct:float=20.0)->bool:
    """Reject empty, locked, crossed, and implausibly wide books before depth analysis."""
    return _orderbook_rejection_reason(bid,ask,max_spread_pct) is None

def _wallex_stats_consistent(bid:float,ask:float,stats_bid:float|None,
                             stats_ask:float|None,max_gap_pct:float=20.0)->bool:
    """Fail closed when Wallex depth top prices materially disagree with market stats."""
    # NaN makes ordinary comparisons false; reject every non-finite
    # quote before calculating a divergence ratio.
    if not all(math.isfinite(float(value)) for value in (bid, ask, max_gap_pct)):
        return False
    if bid<=0 or ask<=0 or max_gap_pct<=0:
        return False
    for observed,reference in ((bid,stats_bid),(ask,stats_ask)):
        if reference is None:
            continue
        try:
            reference=float(reference)
        except (TypeError,ValueError,OverflowError):
            return False
        if not math.isfinite(reference) or reference<=0:
            return False
        if abs(observed-reference)/reference*100.0>max_gap_pct:
            return False
    return True


def _timestamp_epoch(value:Any)->float|None:
    """Parse Unix seconds/milliseconds or an ISO-8601 timestamp."""
    if value is None:
        return None
    try:
        stamp=float(value)
        if stamp>10_000_000_000:
            stamp/=1000.0
        return stamp
    except (TypeError,ValueError):
        pass
    if isinstance(value,str):
        from datetime import datetime, timezone
        try:
            parsed=datetime.fromisoformat(value.strip().replace("Z","+00:00"))
            if parsed.tzinfo is None:
                parsed=parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except ValueError:
            return None
    return None


def _timestamp_age_seconds(value:Any,now:float|None=None)->float|None:
    stamp=_timestamp_epoch(value)
    return None if stamp is None else (time.time() if now is None else now)-stamp


def _wallex_book_with_single_fallback(wallex:Any,symbol:str,bulk_book:dict,
                                      force_refresh:bool=False)->tuple[dict,bool]:
    """Refresh empty books, or suspicious books with an apparent cross-venue edge."""
    bid,ask=_top_of_book(bulk_book)
    if _valid_orderbook(bid,ask) and not force_refresh:
        return bulk_book,False
    reason=("suspicious spread" if force_refresh else
            "invalid/wide spread" if bid>0 and ask>0 else "empty/one-sided")
    try:
        refreshed=wallex.get_depth(symbol)
        fresh_bid,fresh_ask=_top_of_book(refreshed)
        if _valid_orderbook(fresh_bid,fresh_ask):
            log.info("WALLEX SINGLE-BOOK RECOVERY %s reason=%s | bid=%.10g ask=%.10g",
                     symbol,reason,fresh_bid,fresh_ask)
            return refreshed,True
        meta = getattr(wallex, "last_single_depth_meta", {}) or {}
        log.warning(
            "WALLEX SINGLE-BOOK RECOVERY INVALID %s reason=%s | bid=%s ask=%s valid=%s | http=%s cache=%s elapsed=%s bid_count=%s ask_count=%s | bulk=%s | single=%s",
            symbol,reason,fresh_bid,fresh_ask,_valid_orderbook(fresh_bid,fresh_ask),
            meta.get("response_status"),meta.get("cache_status"),meta.get("elapsed_seconds"),
            meta.get("bid_count"),meta.get("ask_count"),
            _book_diagnostic(bulk_book),_book_diagnostic(refreshed),
        )
    except Exception as exc:
        meta = getattr(wallex, "last_single_depth_meta", {}) or {}
        log.warning(
            "WALLEX SINGLE-BOOK RECOVERY FAILED %s reason=%s error=%s | http=%s cache=%s elapsed=%s",
            symbol,reason,type(exc).__name__,meta.get("response_status"),
            meta.get("cache_status"),meta.get("elapsed_seconds"),
        )
    # A failed refresh must not leave a known-suspicious bulk snapshot
    # available to downstream code. Return an empty book so every caller's
    # normal validity gate rejects this market (fail closed).
    return {},False

def _wallex_books_for_cross_exchange_scan(wallex:Any,symbols:list[str])->tuple[dict,str]:
    """Use a verified bulk snapshot or fresh, individually verified Wallex books.

    A cached/unknown bulk response is never used. The individual fallback is
    limited to cross-exchange candidate symbols and still requires HTTP 200,
    explicit X-Cache-Status=MISS, and the normal per-symbol trade-age guard.
    """
    bulk_error=None
    try:
        books=wallex.get_all_depths()
    except Exception as exc:
        books={}
        bulk_error=exc
    meta=getattr(wallex,"last_depth_snapshot_meta",{}) or {}
    if bulk_error is None:
        eligible,reason=wallex_bulk_snapshot_is_eligible(
            meta,WALLEX_MAX_TRADE_AGE_SECONDS
        )
        if eligible:
            return books,reason
    else:
        reason=f"bulk_fetch_{type(bulk_error).__name__}"
    log.warning(
        "WALLEX CROSS-EXCHANGE BULK SNAPSHOT REJECTED | reason=%s; "
        "trying individually verified candidate books",reason
    )
    try:
        # Lazy import avoids a module-import cycle: single_exchange_scan uses
        # the cycle's shared pricing and freshness helpers.
        from live.single_exchange_scan import _wallex_individual_fallback_books
        fallback=_wallex_individual_fallback_books(
            wallex,max_workers=4,symbols=symbols
        )
        log.warning(
            "WALLEX CROSS-EXCHANGE FALLBACK ACCEPTED | requested=%d accepted=%d",
            len(symbols),len(fallback)
        )
        return fallback,"individual_fallback_explicit_cache_miss"
    except Exception as exc:
        log.error(
            "WALLEX CROSS-EXCHANGE FALLBACK FAILED | reason=%s error=%s",
            reason,type(exc).__name__
        )
        raise RuntimeError("Wallex bulk and individually verified fallback unavailable") from exc


def _net_profit_quote(spent:float,proceeds:float)->float:
    """Conservative estimated net P/L in quote currency after both-side fees and slippage."""
    if spent<=0 or proceeds<=0:
        return float("-inf")
    buy_fee=spent*max(0.0,FEE_BUY)
    sell_fee=proceeds*max(0.0,FEE_SELL)
    # Apply the configured slippage allowance to each leg, not just once to the spread.
    slippage_cost=(spent+proceeds)*max(0.0,SLIPPAGE_BPS)/10000.0
    transfer_cost=spent*max(0.0,TRANSFER_COST)
    return proceeds-spent-buy_fee-sell_fee-slippage_cost-transfer_cost


def _net_pct(buy:float,sell:float)->float:
    """Net return percentage for equal-quantity fills at the supplied VWAPs."""
    if buy<=0 or sell<=0:
        return float("-inf")
    # One unit of base asset: quote spent is buy VWAP and quote proceeds is sell VWAP.
    return _net_profit_quote(buy,sell)/buy*100.0


def _level_price_qty(level:Any)->tuple[float,float]:
    try:
        if isinstance(level,dict):
            price=float(level.get("price",level.get("rate",0)) or 0)
            qty=float(level.get("quantity",level.get("amount",level.get("volume",level.get("qty",0)))) or 0)
        elif isinstance(level,(list,tuple)) and len(level)>=2:
            price=float(level[0]); qty=float(level[1])
        else:
            return 0.0,0.0
        return (price,qty) if price>0 and qty>0 else (0.0,0.0)
    except (TypeError,ValueError,IndexError):
        return 0.0,0.0


def _book_levels(depth:Any,side:str)->list[tuple[float,float]]:
    book=_unwrap_depth(depth)
    raw=book.get(side) or []
    if isinstance(raw,dict): raw=[raw]
    levels=[_level_price_qty(x) for x in raw] if isinstance(raw,list) else []
    levels=[x for x in levels if x[0]>0 and x[1]>0]
    return sorted(levels,key=lambda x:x[0],reverse=(side in ("bids","bid")))


def _buy_for_quote(asks:list[tuple[float,float]],quote_amount:float)->tuple[float,float]|None:
    remaining=quote_amount; acquired=0.0; spent=0.0
    for price,available in asks:
        take=min(available,remaining/price)
        if take<=0: continue
        cost=take*price; acquired+=take; spent+=cost; remaining-=cost
        if remaining<=max(1e-10,quote_amount*1e-10):
            return acquired,spent
    return None


def _sell_base(bids:list[tuple[float,float]],base_amount:float)->float|None:
    remaining=base_amount; proceeds=0.0
    for price,available in bids:
        take=min(available,remaining)
        if take<=0: continue
        proceeds+=take*price; remaining-=take
        if remaining<=max(1e-12,base_amount*1e-10):
            return proceeds
    return None

def scan_opportunities(wallex:WallexClient,nobitex:NobitexClient,
                       symbols:list[str],quote_amount:float=10.0,
                       quote_amount_toman:float=10_000_000.0,diagnostics:list[dict]|None=None,
                       scan_stats:dict[str,int]|None=None)->list[ArbitrageOpportunity]:
    opportunities=[]
    stats = scan_stats if scan_stats is not None else {}
    for key in ("symbols_requested","minimum_blocked","minimum_unknown","orderbooks_attempted",
                "orderbooks_received","stale_nobitex","invalid_orderbooks","depth_ineligible",
                "below_min_profit","stale_wallex","qualifying_opportunities",
                "stats_divergence","wallex_empty","wallex_wide","wallex_locked",
                "wallex_recovery_attempted","wallex_recovery_succeeded",
                "wallex_recovery_failed","nobitex_empty","nobitex_wide",
                "nobitex_locked","other_invalid_book"):
        stats[key] = 0
    stats["symbols_requested"] = len(symbols)
    def bump(key:str)->None:
        stats[key] = stats.get(key, 0) + 1
    if quote_amount<=0 or quote_amount_toman<=0:
        raise ValueError("quote amounts must be positive")
    # Prefer the documented all-market endpoints. If either bulk feed fails,
    # abort this cycle rather than mixing books sampled at widely different times.
    wallex_bulk = callable(getattr(wallex, "get_all_depths", None))
    nobitex_bulk = callable(getattr(nobitex, "get_all_depths", None))
    wallex_books = nobitex_books = None
    if wallex_bulk and nobitex_bulk:
        try:
            wallex_books, wallex_snapshot_reason = _wallex_books_for_cross_exchange_scan(
                wallex,symbols
            )
            try:
                nobitex_books = nobitex.get_all_depths()
                log.info("NOBITEX BULK ORDERBOOKS ACCEPTED | books=%d", len(nobitex_books))
            except Exception as bulk_error:
                individual_fetch = getattr(nobitex, "get_depths", None)
                if not callable(individual_fetch):
                    raise
                log.warning(
                    "NOBITEX BULK ORDERBOOK FAILED; trying fresh per-market fallback: %s: %s",
                    type(bulk_error).__name__, str(bulk_error)[:180],
                )
                nobitex_books = individual_fetch(symbols)
            log.info("ORDERBOOKS READY | Wallex=%d Nobitex=%d | wallex_snapshot=%s",
                     len(wallex_books), len(nobitex_books), wallex_snapshot_reason)
        except Exception as exc:
            log.error("BULK ORDERBOOK FETCH FAILED; cycle aborted fail-closed: %s: %s",
                      type(exc).__name__, str(exc)[:240])
            return []
    wallex_trade_age_cache:dict[str,float]={}
    for symbol in symbols:
        is_toman=symbol.upper().endswith("TMN")
        active_quote_amount=quote_amount_toman if is_toman else quote_amount
        quote_currency="TOMAN" if is_toman else "USDT"
        # Both exchanges must publish valid minimum-notional rules; unknown means skip.
        try:
            wallex_rules = wallex.get_market_constraints(symbol)
            nobitex_rules = nobitex.get_market_constraints(symbol)
            minimums = [float(wallex_rules["min_notional"]), float(nobitex_rules["min_notional"])]
            if any(value <= 0 for value in minimums):
                raise ValueError("non-positive minimum notional")
            required_minimum = max(minimums)
            if active_quote_amount + 1e-9 < required_minimum:
                log.info("MINIMUM ORDER BLOCK %s: requested=%.8g %s Wallex_min=%.8g Nobitex_min=%.8g; skipped",
                         symbol, active_quote_amount, quote_currency, minimums[0], minimums[1])
                bump("minimum_blocked")
                continue
        except Exception as exc:
            bump("minimum_unknown")
            log.warning("MINIMUM ORDER UNKNOWN %s: %s; skipped fail-closed", symbol, type(exc).__name__)
            continue
        bump("orderbooks_attempted")
        wallex_original_reason=None
        wallex_recovery_failed=False
        try:
            if wallex_books is not None and nobitex_books is not None:
                w_depth = wallex_books.get(symbol)
                n_depth = nobitex_books.get(symbol)
                if not isinstance(w_depth, dict) or not isinstance(n_depth, dict):
                    raise RuntimeError("bulk orderbook missing for one or both exchanges")
            else:
                # Compatibility path for older test doubles and external clients.
                w_depth=wallex.get_depth(symbol)
                n_depth=nobitex.get_depth(symbol)
            bump("orderbooks_received")
            if is_toman:
                n_depth=_nobitex_rial_book_to_toman(n_depth)
            if wallex_books is not None:
                # A wide Wallex bulk spread is refreshed only when the opposite
                # venue suggests a potentially profitable cross, avoiding dozens
                # of unnecessary single-market requests on every scan.
                raw_wb,raw_wa=_top_of_book(w_depth)
                raw_nb,raw_na=_top_of_book(n_depth)
                # Preserve the original bulk-book rejection reason before a
                # failed single-book refresh deliberately discards that snapshot.
                wallex_original_reason=_orderbook_rejection_reason(raw_wb,raw_wa)
                wallex_recovery_failed=False
                wallex_suspicious=not _valid_orderbook(raw_wb,raw_wa)
                nobitex_valid=_valid_orderbook(raw_nb,raw_na)
                apparent_edge=(
                    (raw_nb/raw_wa-1.0)*100.0 if raw_wa>0 else float("-inf"),
                    (raw_wb/raw_na-1.0)*100.0 if raw_na>0 else float("-inf"),
                )
                refresh_suspicious=(wallex_suspicious and nobitex_valid
                                    and max(apparent_edge)>MIN_PROFIT_PCT)
                wallex_recovery_attempted=wallex_suspicious or refresh_suspicious
                if wallex_recovery_attempted:
                    bump("wallex_recovery_attempted")
                w_depth,wallex_recovery_used=_wallex_book_with_single_fallback(
                    wallex,symbol,w_depth,force_refresh=refresh_suspicious
                )
                wallex_recovery_failed=wallex_recovery_attempted and not bool(w_depth)
                if wallex_recovery_attempted and not wallex_recovery_failed:
                    bump("wallex_recovery_succeeded")
                elif wallex_recovery_failed:
                    bump("wallex_recovery_failed")
                if wallex_recovery_attempted:
                    log.info("WALLEX RECOVERY RESULT %s | attempted=true succeeded=%s failed=%s",
                             symbol,not wallex_recovery_failed,wallex_recovery_failed)
                nobitex_age=_timestamp_age_seconds(_unwrap_depth(n_depth).get("lastUpdate"))
                if nobitex_age is None or nobitex_age < -30 or nobitex_age > 180:
                    bump("stale_nobitex")
                    log.warning("STALE/UNTIMED NOBITEX BOOK %s; skipped fail-closed (age_seconds=%s)",
                                symbol, "unknown" if nobitex_age is None else f"{nobitex_age:.1f}")
                    continue
            wb,wa=_top_of_book(w_depth)
            nb,na=_top_of_book(n_depth)
            # Compare Wallex depth with independent bid/ask references in /v1/markets.
            # Diagnostic only: this never relaxes the scanner's safety filters.
            stats_bid=wallex_rules.get("stats_bid")
            stats_ask=wallex_rules.get("stats_ask")
            if (stats_bid is not None or stats_ask is not None) and wb>0 and wa>0:
                bid_gap=(f"{abs(wb-float(stats_bid))/float(stats_bid)*100.0:.2f}%"
                         if stats_bid is not None else "n/a")
                ask_gap=(f"{abs(wa-float(stats_ask))/float(stats_ask)*100.0:.2f}%"
                         if stats_ask is not None else "n/a")
                if not _wallex_stats_consistent(wb,wa,stats_bid,stats_ask):
                    log.warning(
                        "WALLEX BOOK/MARKET-STATS DIVERGENCE %s | depth_bid=%.10g stats_bid=%s bid_gap=%s | depth_ask=%.10g stats_ask=%s ask_gap=%s | stats_last=%s",
                        symbol,wb,stats_bid if stats_bid is not None else "n/a",bid_gap,
                        wa,stats_ask if stats_ask is not None else "n/a",ask_gap,
                        wallex_rules.get("stats_last"),
                    )
                    if diagnostics is not None:
                        diagnostics.append({"symbol":symbol,
                            "reason":"قیمت دفتر سفارش والکس با مرجع آمار بازار بیش از ۲۰٪ اختلاف دارد",
                            "quote_currency":quote_currency})
                    log.warning("WALLEX MARKET-STATS GUARD %s; skipped fail-closed",symbol)
                    bump("invalid_orderbooks")
                    bump("stats_divergence")
                    continue
        except Exception as exc:
            log.warning("orderbook fetch failed for %s: %s",symbol,exc)
            continue
        if not _valid_orderbook(wb,wa) or not _valid_orderbook(nb,na):
            bump("invalid_orderbooks")
            wallex_reason=_orderbook_rejection_reason(wb,wa)
            nobitex_reason=_orderbook_rejection_reason(nb,na)
            if wallex_recovery_failed and wallex_original_reason is not None:
                wallex_reason=wallex_original_reason
            for venue, reason in (("wallex", wallex_reason), ("nobitex", nobitex_reason)):
                if reason is None:
                    continue
                if reason.startswith("empty_"):
                    bump(f"{venue}_empty")
                elif reason == "spread_over_limit":
                    bump(f"{venue}_wide")
                elif reason == "locked_or_crossed":
                    bump(f"{venue}_locked")
                else:
                    bump("other_invalid_book")
            if diagnostics is not None:
                diagnostics.append({"symbol":symbol,
                    "reason":f"دفتر سفارش نامعتبر؛ والکس: {wallex_reason or 'معتبر'}؛ نوبیتکس: {nobitex_reason or 'معتبر'}",
                    "quote_currency":quote_currency})
            log.warning(
                "INVALID ORDERBOOK %s; skipped fail-closed "
                "(Wallex bid=%s ask=%s reason=%s; Nobitex bid=%s ask=%s reason=%s)",
                symbol, wb, wa, wallex_reason or "valid",
                nb, na, nobitex_reason or "valid",
            )
            continue
        wallex_spread=(wa-wb)/wb*100.0
        nobitex_spread=(na-nb)/nb*100.0
        log.info("BOOK %s | Wallex bid=%.10g ask=%.10g spread=%.4f%% | Nobitex bid=%.10g ask=%.10g spread=%.4f%%", symbol, wb, wa, wallex_spread, nb, na, nobitex_spread)

        w_asks=_book_levels(w_depth,"asks") or _book_levels(w_depth,"ask")
        w_bids=_book_levels(w_depth,"bids") or _book_levels(w_depth,"bid")
        n_asks=_book_levels(n_depth,"asks") or _book_levels(n_depth,"ask")
        n_bids=_book_levels(n_depth,"bids") or _book_levels(n_depth,"bid")
        if not all((w_asks,w_bids,n_asks,n_bids)):
            bump("depth_ineligible")
            if diagnostics is not None:
                diagnostics.append({"symbol":symbol,"reason":"عمق سفارش یا حجم قابل اتکا در پاسخ بازار موجود نیست",
                    "quote_currency":quote_currency})
            log.warning("DEPTH %s unavailable: quantity fields missing; top-of-book only, not eligible for opportunity signal",symbol)
            continue

        directions=(
            ("wallex",w_asks,"nobitex",n_bids),
            ("nobitex",n_asks,"wallex",w_bids),
        )
        for buy_ex,asks,sell_ex,bids in directions:
            buy_fill=_buy_for_quote(asks,active_quote_amount)
            if buy_fill is None:
                bump("depth_ineligible")
                log.info("DEPTH %s buy=%s insufficient asks for quote_amount=%.4f %s",symbol,buy_ex,active_quote_amount,quote_currency)
                continue
            base_qty,spent=buy_fill
            # Enforce any published base-quantity minimum as well as quote notional.
            minimum_base_qty = max(
                float(wallex_rules.get("min_qty", 0.0) or 0.0),
                float(nobitex_rules.get("min_qty", 0.0) or 0.0),
            )
            if minimum_base_qty > 0 and base_qty + max(1e-12, minimum_base_qty * 1e-9) < minimum_base_qty:
                log.info("MINIMUM QUANTITY BLOCK %s: requested=%.10g base minimum=%.10g; skipped",
                         symbol, base_qty, minimum_base_qty)
                continue
            proceeds=_sell_base(bids,base_qty)
            if proceeds is None:
                bump("depth_ineligible")
                log.info("DEPTH %s sell=%s insufficient bids for base_amount=%.10g",symbol,sell_ex,base_qty)
                continue
            buy_avg=spent/base_qty
            sell_avg=proceeds/base_qty
            gross=(proceeds/spent-1.0)*100.0
            net_quote=_net_profit_quote(spent,proceeds)
            net=net_quote/spent*100.0
            log.info("DEPTH %s buy=%s sell=%s quote=%.4f base=%.10g buy_vwap=%.10g sell_vwap=%.10g gross=%.4f%% fees=%.8g slippage=%.8g transfer=%.8g estimated_net=%.4f%% net_quote=%.8g required=%.4f%%",
                     symbol,buy_ex,sell_ex,spent,base_qty,buy_avg,sell_avg,gross,
                     spent*max(0.0,FEE_BUY)+proceeds*max(0.0,FEE_SELL),
                     (spent+proceeds)*max(0.0,SLIPPAGE_BPS)/10000.0,
                     spent*max(0.0,TRANSFER_COST),net,net_quote,MIN_PROFIT_PCT)
            if net < MIN_PROFIT_PCT:
                bump("below_min_profit")
                # Preserve the best rejected spreads for diagnosis and Telegram reporting.
                # These are near-misses only; they never enter the execution queue.
                if diagnostics is not None:
                    diagnostics.append({
                        "symbol": symbol,
                        "reason": "سود خالص پس از کارمزد و لغزش کمتر از حداقل تعیین‌شده است",
                        "estimated_net_pct": net,
                        "estimated_net_quote": net_quote,
                        "quote_currency": quote_currency,
                        "buy_exchange": buy_ex,
                        "sell_exchange": sell_ex,
                        "buy_price": buy_avg,
                        "sell_price": sell_avg,
                        "quote_amount": spent,
                        "required_net_pct": MIN_PROFIT_PCT,
                    })
                continue
            if net>=MIN_PROFIT_PCT:
                log.info(
                    "MINIMUM ORDER PASSED %s | requested=%.4f %s "
                    "Wallex_min=%.8g Nobitex_min=%.8g effective_min=%.8g",
                    symbol, spent, quote_currency, minimums[0], minimums[1],
                    required_minimum,
                )
                # Wallex order books have no per-book timestamp. Require a recent
                # public trade as an activity/freshness proxy before emitting a signal.
                get_trade_stamp=getattr(wallex,"get_latest_trade_timestamp",None)
                if callable(get_trade_stamp):
                    try:
                        trade_fetch_started=time.monotonic()
                        trade_stamp=wallex_trade_age_cache.get(symbol)
                        trade_timestamp_cached=trade_stamp is not None
                        if trade_stamp is None:
                            trade_stamp=float(get_trade_stamp(symbol))
                            wallex_trade_age_cache[symbol]=trade_stamp
                        trade_fetch_elapsed=max(0.0,time.monotonic()-trade_fetch_started)
                        trade_age=time.time()-trade_stamp
                        log.info("WALLEX TRADE ACTIVITY CHECK %s | age_seconds=%.1f fetch_seconds=%.3f cached=%s threshold_seconds=%d",
                                 symbol,trade_age,trade_fetch_elapsed,trade_timestamp_cached,WALLEX_MAX_TRADE_AGE_SECONDS)
                        if not _wallex_trade_age_is_fresh(trade_age):
                            if diagnostics is not None:
                                diagnostics.append({"symbol":symbol,"reason":"فعالیت معاملاتی والکس قدیمی است",
                                    "estimated_net_pct":net,"estimated_net_quote":net_quote,
                                    "quote_currency":quote_currency,"age_seconds":trade_age,
                                    "trade_timestamp_fetch_seconds":trade_fetch_elapsed,
                                    "buy_exchange":buy_ex,"sell_exchange":sell_ex,
                                    "buy_price":buy_avg,"sell_price":sell_avg,
                                    "quote_amount":spent})
                            bump("stale_wallex")
                            log.warning("STALE WALLEX TRADE ACTIVITY %s; opportunity suppressed (age_seconds=%.1f fetch_seconds=%.3f cached=%s estimated_net=%.4f%% net_quote=%.8g %s)",
                                        symbol,trade_age,trade_fetch_elapsed,trade_timestamp_cached,net,net_quote,quote_currency)
                            continue
                    except Exception as freshness_exc:
                        if diagnostics is not None:
                            diagnostics.append({"symbol":symbol,"reason":"زمان آخرین معامله والکس قابل تأیید نیست",
                                "estimated_net_pct":net,"estimated_net_quote":net_quote,
                                "quote_currency":quote_currency,"age_seconds":None,
                                "freshness_status":"unavailable",
                                "buy_exchange":buy_ex,"sell_exchange":sell_ex,
                                "buy_price":buy_avg,"sell_price":sell_avg,
                                "quote_amount":spent})
                        bump("stale_wallex")
                        log.warning("WALLEX TRADE FRESHNESS UNAVAILABLE %s; opportunity suppressed: %s",
                                    symbol,type(freshness_exc).__name__)
                        continue
                bump("qualifying_opportunities")
                opportunities.append(ArbitrageOpportunity(
                    symbol=symbol,buy_exchange=buy_ex,sell_exchange=sell_ex,
                    buy_price=buy_avg,sell_price=sell_avg,estimated_net_profit_pct=net,
                    estimated_net_profit_quote=net_quote,
                    quote_currency=quote_currency))
    return sorted(opportunities,key=lambda x:x.estimated_net_profit_pct,reverse=True)

def execute_fiat_paper_opportunity(opp:ArbitrageOpportunity,amount_toman:float,execution_id:str|None=None)->dict:
    """Record a paired Toman-denominated paper simulation; never sends exchange orders."""
    from datetime import datetime, timezone
    import hashlib
    import json
    import os
    import tempfile
    import time
    from pathlib import Path
    from live.paper_ledger import PaperLedger

    if getattr(opp,"quote_currency","USDT")!="TOMAN":
        return {"executed":False,"error":"FIAT_LEDGER_REQUIRES_TOMAN_OPPORTUNITY"}
    if not PAPER_MODE or ENABLE_LIVE_TRADING:
        return {"executed":False,"error":"PAPER_LOCK_REQUIRED; no exchange order sent"}
    if amount_toman<=0 or opp.buy_price<=0 or opp.sell_price<=0:
        return {"executed":False,"error":"Invalid Toman paper amount or price"}

    namespace=execution_id or str(int(datetime.now(timezone.utc).timestamp()))
    identity="|".join((opp.symbol.upper(),opp.buy_exchange.lower(),opp.sell_exchange.lower(),f"{amount_toman:.2f}",str(namespace)))
    tag=hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
    db_dsn=os.getenv("SUPABASE_DB_URL","").strip()
    db_required=os.getenv("PAPER_DB_REQUIRED","false").strip().lower() in ("1","true","yes","on")
    if db_dsn or db_required:
        if not db_dsn:
            return {"executed":False,"error":"SUPABASE_DB_URL_REQUIRED; persistent paper store unavailable; no local fallback"}
        quantity=amount_toman/opp.buy_price
        buy_cost=quantity*opp.buy_price
        sell_proceeds=quantity*opp.sell_price
        gross=sell_proceeds-buy_cost
        fees=buy_cost*FEE_BUY+sell_proceeds*FEE_SELL
        slippage_cost=(buy_cost+sell_proceeds)*max(0.0,SLIPPAGE_BPS)/10000.0
        transfer_cost=buy_cost*max(0.0,TRANSFER_COST)
        net=gross-fees-slippage_cost-transfer_cost
        try:
            from live.paper_store_postgres import PostgresFiatPaperStore
            stored=PostgresFiatPaperStore(db_dsn).record_pair(
                execution_id=tag, symbol=opp.symbol,
                buy_exchange=opp.buy_exchange, sell_exchange=opp.sell_exchange,
                quantity=quantity, buy_price=opp.buy_price, sell_price=opp.sell_price,
                buy_cost=buy_cost, sell_proceeds=sell_proceeds, gross=gross,
                fees=fees, slippage_cost=slippage_cost, transfer_cost=transfer_cost,
                net=net, max_daily_loss=MAX_DAILY_LOSS_TOMAN,
                cooldown_seconds=COOLDOWN_SECONDS,
            )
            if not stored.get("executed"):
                return stored
            return {**stored, "symbol":opp.symbol, "quantity":quantity,
                    "buy_price":opp.buy_price, "sell_price":opp.sell_price,
                    "gross_pnl_toman":gross, "fees_toman":fees,
                    "slippage_cost_toman":slippage_cost,
                    "transfer_cost_toman":transfer_cost, "paper_pnl_toman":net,
                    "reconciliation":{"ok":True,"backend":"supabase-postgres","orders":2},
                    "message":"FIAT PAPER SIMULATION ONLY — durable atomic database record; no exchange order sent."}
        except Exception as db_exc:
            log.error("SUPABASE PAPER LEDGER FAILED CLOSED: %s", type(db_exc).__name__)
            return {"executed":False,"error":"SUPABASE_PAPER_LEDGER_FAILED_CLOSED: "+type(db_exc).__name__}
    ledger=PaperLedger(os.getenv("FIAT_PAPER_LEDGER_PATH","data/fiat-paper-orders.json"))
    buy_id=f"{tag}-buy"; sell_id=f"{tag}-sell"
    existing={x.client_order_id for x in ledger.list_orders()}
    duplicate=buy_id in existing and sell_id in existing

    risk_path=Path(os.getenv("FIAT_PAPER_RISK_STATE_PATH","data/fiat-paper-risk.json"))
    try:
        risk_state=json.loads(risk_path.read_text(encoding="utf-8"))
        if not isinstance(risk_state,dict) or risk_state.get("mode")!="fiat-paper-risk":
            raise ValueError("Invalid fiat paper risk state")
    except FileNotFoundError:
        risk_state={}
    today=datetime.now(timezone.utc).date().isoformat()
    if risk_state.get("day")!=today:
        risk_state={"mode":"fiat-paper-risk","day":today,"daily_pnl_toman":0.0,"trade_count":0,"last_trade_ts":0.0}
    if not duplicate:
        daily_pnl=float(risk_state.get("daily_pnl_toman",0.0))
        if daily_pnl<=-MAX_DAILY_LOSS_TOMAN:
            return {"executed":False,"error":f"FIAT_PAPER_DAILY_LOSS_LIMIT ({daily_pnl:.0f} Toman)"}
        remaining=COOLDOWN_SECONDS-(time.time()-float(risk_state.get("last_trade_ts",0.0)))
        if risk_state.get("last_trade_ts") and remaining>0:
            return {"executed":False,"error":f"FIAT_PAPER_COOLDOWN ({int(remaining)}s)"}

    quantity=amount_toman/opp.buy_price
    buy=ledger.create_order(client_order_id=buy_id,symbol=opp.symbol,exchange=opp.buy_exchange,
        side="buy",quantity=quantity,limit_price=opp.buy_price)
    sell=ledger.create_order(client_order_id=sell_id,symbol=opp.symbol,exchange=opp.sell_exchange,
        side="sell",quantity=quantity,limit_price=opp.sell_price)
    if buy.status in ("open","partially_filled"):
        ledger.apply_fill(buy.order_id,buy.quantity-buy.filled_quantity,opp.buy_price)
    if sell.status in ("open","partially_filled"):
        ledger.apply_fill(sell.order_id,sell.quantity-sell.filled_quantity,opp.sell_price)
    buy=ledger.get_order(buy.order_id); sell=ledger.get_order(sell.order_id)
    reconciliation=ledger.reconcile()
    if not reconciliation["ok"] or buy.status!="filled" or sell.status!="filled":
        return {"executed":False,"paper":True,"error":"FIAT paper pair reconciliation/fill failed",
                "buy_status":buy.status,"sell_status":sell.status,"reconciliation":reconciliation}

    buy_cost=buy.filled_quantity*buy.average_fill_price
    sell_proceeds=sell.filled_quantity*sell.average_fill_price
    gross=sell_proceeds-buy_cost
    fees=buy_cost*FEE_BUY+sell_proceeds*FEE_SELL
    slippage_cost=(buy_cost+sell_proceeds)*max(0.0,SLIPPAGE_BPS)/10000.0
    transfer_cost=buy_cost*max(0.0,TRANSFER_COST)
    net=gross-fees-slippage_cost-transfer_cost
    recorded_ids=set(risk_state.get("recorded_execution_ids",[]))
    if tag not in recorded_ids:
        # Recovery-safe: if a run stopped after ledger fills but before risk-state save,
        # the next retry records this completed pair exactly once.
        risk_state["daily_pnl_toman"]=float(risk_state.get("daily_pnl_toman",0.0))+net
        risk_state["trade_count"]=int(risk_state.get("trade_count",0))+1
        risk_state["last_trade_ts"]=time.time()
        recorded_ids.add(tag)
        risk_state["recorded_execution_ids"]=sorted(recorded_ids)
        risk_path.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(prefix=risk_path.name,dir=str(risk_path.parent))
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as stream:
                json.dump(risk_state,stream,ensure_ascii=False,sort_keys=True)
                stream.flush(); os.fsync(stream.fileno())
            os.replace(tmp,risk_path)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
    return {"executed":True,"paper":True,"duplicate":duplicate,"symbol":opp.symbol,
            "quantity":quantity,"buy_price":buy.average_fill_price,"sell_price":sell.average_fill_price,
            "gross_pnl_toman":gross,"fees_toman":fees,"slippage_cost_toman":slippage_cost,
            "transfer_cost_toman":transfer_cost,"paper_pnl_toman":net,
            "daily_pnl_toman":float(risk_state.get("daily_pnl_toman",0.0)),
            "trade_count":int(risk_state.get("trade_count",0)),"reconciliation":reconciliation,
            "message":"FIAT PAPER SIMULATION ONLY — indicative VWAP fills; no exchange order sent."}


def _execute_opportunity_locked(opp:ArbitrageOpportunity,live:bool=False,
                        risk:RiskManager|None=None,amount_usdt:float=0.0,
                        execution_id:str|None=None)->dict:
    """Create an indicative local paired paper fill; never calls exchange order endpoints."""
    from datetime import datetime, timezone
    import hashlib
    import os
    from live.paper_ledger import PaperLedger

    risk=risk or RiskManager()
    if live or ENABLE_LIVE_TRADING or not PAPER_MODE:
        return {"executed":False,"error":
                "LIVE_LOCKED: paper mode must remain enabled; no exchange order sent."}
    if amount_usdt<=0 or opp.buy_price<=0 or opp.sell_price<=0:
        return {"executed":False,"error":"Invalid paper amount or price."}

    quantity=float(amount_usdt)/float(opp.buy_price)
    # Stable per scan-cycle namespace: retries of the same scan are idempotent,
    # while later scans may use refreshed VWAP prices without colliding with old rows.
    namespace = execution_id or os.getenv("PAPER_EXECUTION_ID")
    if not namespace:
        namespace = str(int(datetime.now(timezone.utc).timestamp()))
    identity="|".join((opp.symbol.upper(),opp.buy_exchange.lower(),
                       opp.sell_exchange.lower(),f"{amount_usdt:.8f}",str(namespace)))
    tag=hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
    ledger=PaperLedger(os.getenv("PAPER_LEDGER_PATH","data/paper-orders.json"))
    buy_client_id=f"{tag}-buy"
    sell_client_id=f"{tag}-sell"
    prior_ids={x.client_order_id for x in ledger.list_orders()}
    duplicate_pair=buy_client_id in prior_ids and sell_client_id in prior_ids
    buy=ledger.create_order(client_order_id=buy_client_id,symbol=opp.symbol,
        exchange=opp.buy_exchange,side="buy",quantity=quantity,limit_price=opp.buy_price)
    sell=ledger.create_order(client_order_id=sell_client_id,symbol=opp.symbol,
        exchange=opp.sell_exchange,side="sell",quantity=quantity,limit_price=opp.sell_price)

    # This is an indicative simulation at scanner VWAP, not a claim of executable fills.
    if buy.status in ("open","partially_filled"):
        ledger.apply_fill(buy.order_id,buy.quantity-buy.filled_quantity,opp.buy_price)
    if sell.status in ("open","partially_filled"):
        ledger.apply_fill(sell.order_id,sell.quantity-sell.filled_quantity,opp.sell_price)
    buy=ledger.get_order(buy.order_id)
    sell=ledger.get_order(sell.order_id)
    report=ledger.reconcile()
    if not report["ok"]:
        return {"executed":False,"paper":True,"error":"Paper ledger reconciliation failed",
                "reconciliation":report}
    if buy.status!="filled" or sell.status!="filled":
        return {"executed":False,"paper":True,"error":"Paired paper orders are not both filled",
                "buy_status":buy.status,"sell_status":sell.status,"reconciliation":report}

    buy_cost=buy.filled_quantity*buy.average_fill_price
    sell_proceeds=sell.filled_quantity*sell.average_fill_price
    gross_pnl=sell_proceeds-buy_cost
    fees=buy_cost*FEE_BUY+sell_proceeds*FEE_SELL
    slippage_cost=(buy_cost+sell_proceeds)*max(0.0,SLIPPAGE_BPS)/10000.0
    transfer_cost=buy_cost*max(0.0,TRANSFER_COST)
    net_pnl=gross_pnl-fees-slippage_cost-transfer_cost
    return {"executed":True,"paper":True,"duplicate":duplicate_pair,
            "symbol":opp.symbol,"buy_order_id":buy.order_id,"sell_order_id":sell.order_id,
            "quantity":quantity,"buy_price":buy.average_fill_price,
            "sell_price":sell.average_fill_price,
            "gross_pnl_quote":gross_pnl,"fees_quote":fees,
            "slippage_cost_quote":slippage_cost,"transfer_cost_quote":transfer_cost,
            "paper_pnl_quote":net_pnl,
            "risk_daily_pnl_quote":risk.state.daily_pnl,
            "risk_trade_count":risk.state.trade_count,
            "estimated_net_profit_pct":opp.estimated_net_profit_pct,
            "reconciliation":report,
            "message":"PAPER SIMULATION ONLY — indicative VWAP fills; no exchange order sent."}

def execute_opportunity(opp:ArbitrageOpportunity,live:bool=False,
                        risk:RiskManager|None=None,amount_usdt:float=0.0,
                        execution_id:str|None=None)->dict:
    """Run one complete paper pair under a cross-process risk execution lock."""
    risk = risk or RiskManager()
    # Keep lightweight injected risk doubles used by integrations/tests compatible.
    if not hasattr(risk, "execution_guard"):
        allowed, reason = risk.can_trade()
        if not allowed:
            return {"executed": False, "error": reason}
        result = _execute_opportunity_locked(
            opp, live=live, risk=risk, amount_usdt=amount_usdt,
            execution_id=execution_id,
        )
        if result.get("executed") and not result.get("duplicate"):
            risk.on_trade_opened()
            risk.on_trade_closed(result["paper_pnl_quote"])
        return result
    with risk.execution_guard() as (allowed, reason):
        if not allowed:
            return {"executed": False, "error": reason}
        result = _execute_opportunity_locked(
            opp, live=live, risk=risk, amount_usdt=amount_usdt,
            execution_id=execution_id,
        )
        if result.get("executed") and not result.get("duplicate"):
            risk.record_trade_locked(result["paper_pnl_quote"])
        result["risk_daily_pnl_quote"] = risk.state.daily_pnl
        result["risk_trade_count"] = risk.state.trade_count
        return result

# Compatibility with the previous helper name.
def execute_cycle(opp:ArbitrageOpportunity,amount_base:float,live:bool=False)->dict:
    return execute_opportunity(opp,live=live,amount_usdt=amount_base*opp.buy_price)
