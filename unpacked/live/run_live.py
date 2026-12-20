"""Safe dynamic scanner entry point. Real trading is deliberately blocked."""
from __future__ import annotations
import argparse
import json
import logging
import os
import signal
import time
from datetime import datetime, timezone
from pathlib import Path

from live.cycle import scan_opportunities, execute_opportunity, execute_fiat_paper_opportunity
from live.exchanges import WallexClient, NobitexClient
from live.risk import RiskManager
from live.account import WallexAccount, NobitexAccount, AccountAPIError
from live.balance_gate import check_opportunity_balance, log_balance_snapshot
from live.order_recovery import read_only_open_order_guard
from live.exchange_order_store import ExchangeOrderStore, reconcile_unresolved_orders
from live.exchange_order_store_postgres import PostgresExchangeOrderStore
from config import (
    SCAN_INTERVAL, DEFAULT_SYMBOLS, TRADE_AMOUNT_USDT, TRADE_AMOUNT_TOMAN,
    MAX_DAILY_LOSS, MAX_CONCURRENT_ORDERS, COOLDOWN_SECONDS,
    STOP_ON_LOSS, PUBLIC_SCAN_ONLY, PAPER_MODE, ENABLE_LIVE_TRADING,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)-16s %(levelname)-7s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("live.run")
_running = True


def _safe_account_error(exc: Exception) -> str:
    """Expose useful sanitized account diagnostics without leaking credentials."""
    if not isinstance(exc, AccountAPIError):
        return type(exc).__name__
    import re
    detail = re.sub(r"(?i)(api[-_ ]?key|signature|token|authorization)\\s*[:=]\\s*\\S+",
                    r"\\1=[redacted]", str(exc))
    detail = re.sub(r"[A-Za-z0-9_./+=:-]{20,}", "[redacted]", detail)
    return f"{type(exc).__name__}: {' '.join(detail.split())[:160]}"


def _paper_virtual_inventory_enabled() -> bool:
    """Allow synthetic inventory only inside an explicitly safe paper-only run."""
    configured = os.getenv("PAPER_VIRTUAL_INVENTORY", "false").strip().lower()
    requested = configured in ("1", "true", "yes", "on")
    return requested and PAPER_MODE and not ENABLE_LIVE_TRADING


def _initialize_paper_artifacts(risk: RiskManager) -> None:
    """Create valid empty paper artifacts so every diagnostic run is downloadable."""
    ledger_paths = (
        os.getenv("PAPER_LEDGER_PATH", "data/paper-orders.json"),
        os.getenv("FIAT_PAPER_LEDGER_PATH", "data/fiat-paper-orders.json"),
    )
    for raw_path in ledger_paths:
        path = Path(raw_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(
                json.dumps({"mode": "paper", "orders": []}, ensure_ascii=False, sort_keys=True) + "\n",
                encoding="utf-8",
            )

    # Persist the initialized USD/USDT risk state even when no paper fill occurs.
    risk._save()

    fiat_risk_path = Path(os.getenv("FIAT_PAPER_RISK_STATE_PATH", "data/fiat-paper-risk.json"))
    fiat_risk_path.parent.mkdir(parents=True, exist_ok=True)
    if not fiat_risk_path.exists():
        today = datetime.now(timezone.utc).date().isoformat()
        fiat_risk_path.write_text(
            json.dumps({
                "mode": "fiat-paper-risk", "day": today,
                "daily_pnl_toman": 0.0, "trade_count": 0, "last_trade_ts": 0.0,
                "recorded_execution_ids": [],
            }, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )


def _sig_handler(sig, frame):
    global _running
    _running = False
    log.info("Stopping after current scan (signal %s)", sig)


def _get_markets_with_retry(exchange_name: str, client: Any, attempts: int = 3,
                            delay_seconds: float = 2.0) -> set[str]:
    """Fetch a market catalogue with bounded retries for transient network failures."""
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            markets = client.get_markets()
            if not markets:
                raise RuntimeError(f"{exchange_name} returned an empty market catalogue")
            return set(markets)
        except Exception as exc:
            last_error = exc
            if attempt >= attempts:
                break
            log.warning(
                "MARKET DISCOVERY RETRY | exchange=%s attempt=%d/%d error=%s: %s",
                exchange_name, attempt, attempts, type(exc).__name__, str(exc)[:180],
            )
            time.sleep(delay_seconds)
    detail = (
        f"; last_error={type(last_error).__name__}: {str(last_error)[:180]}"
        if last_error is not None else ""
    )
    raise RuntimeError(
        f"{exchange_name} market discovery failed after {attempts} attempts{detail}"
    ) from last_error


def discover_common_symbols(wallex: WallexClient, nobitex: NobitexClient) -> list[str]:
    """Discover common USDT and Toman-quoted spot markets on both exchanges."""
    wallex_symbols = _get_markets_with_retry("Wallex", wallex)
    nobitex_count: int | str = "unavailable"
    try:
        nobitex_symbols = _get_markets_with_retry("Nobitex", nobitex)
        nobitex_count = len(nobitex_symbols)
        common = wallex_symbols & nobitex_symbols
    except Exception as exc:
        # Market discovery is advisory here: the cross-exchange scanner will
        # request each candidate Nobitex book individually and accept only
        # exchange-timestamped books within the 180-second freshness limit.
        # Do not infer that a Wallex symbol exists on Nobitex; absent books are
        # rejected by the scanner, never synthesized.
        log.warning(
            "NOBITEX MARKET CATALOGUE UNAVAILABLE; using Wallex symbols only as "
            "individual-book candidates: %s: %s",
            type(exc).__name__, str(exc)[:180],
        )
        common = wallex_symbols
    selected = sorted(
        s for s in common
        if (s.endswith("USDT") or s.endswith("TMN")) and len(s) > 4
    )
    usdt_count = sum(s.endswith("USDT") for s in selected)
    toman_count = sum(s.endswith("TMN") for s in selected)
    log.info(
        "MARKET DISCOVERY | Wallex=%d Nobitex=%s common=%d common_USDT=%d common_Toman=%d",
        len(wallex_symbols), nobitex_count, len(common), usdt_count, toman_count,
    )
    if not selected:
        raise RuntimeError("No common open USDT or Toman markets were found; scan aborted safely")
    return selected


def main():
    parser = argparse.ArgumentParser(description="Dynamic Wallex/Nobitex arbitrage scanner")
    parser.add_argument("--live", action="store_true", help="Request live mode (always blocked)")
    parser.add_argument("--symbols", default="", help="Optional comma-separated explicit symbol list")
    parser.add_argument("--all-common-markets", action="store_true",
                        help="Discover all common active USDT spot markets automatically")
    parser.add_argument("--amount", type=float, default=TRADE_AMOUNT_USDT)
    parser.add_argument("--interval", type=int, default=SCAN_INTERVAL)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if args.amount <= 0:
        parser.error("--amount must be positive")
    if args.live:
        log.error("LIVE MODE BLOCKED: no real orders can be submitted.")
        raise SystemExit(2)

    risk = RiskManager(MAX_DAILY_LOSS, MAX_CONCURRENT_ORDERS, COOLDOWN_SECONDS, STOP_ON_LOSS)
    _initialize_paper_artifacts(risk)
    wallex, nobitex = WallexClient(), NobitexClient()

    # Durable startup recovery is read-only. Prefer hosted PostgreSQL for
    # ephemeral GitHub runners; SQLite is accepted only on a persistent disk.
    if not PUBLIC_SCAN_ONLY:
        journal_dsn = os.getenv("SUPABASE_DB_URL", "").strip()
        journal_path = os.getenv("EXCHANGE_ORDER_DB_PATH", "").strip()
        if journal_dsn:
            journal_factory = lambda: PostgresExchangeOrderStore(journal_dsn)
        elif journal_path:
            journal_factory = lambda: ExchangeOrderStore(journal_path)
        else:
            journal_factory = None
        if journal_factory is None:
            log.error(
                "PERSISTENT ORDER JOURNAL NOT CONFIGURED: set SUPABASE_DB_URL "
                "to the private Supabase database connection string or mount a durable SQLite disk; "
                "startup recovery unavailable; LIVE remains disabled"
            )
        else:
            try:
                journal = journal_factory()
                recovery = reconcile_unresolved_orders(
                    journal, WallexAccount(), NobitexAccount()
                )
                log.info(
                    "PERSISTENT ORDER JOURNAL RECOVERY | backend=%s checked=%d unresolved=%d "
                    "integrity_ok=%s safe_to_submit=%s",
                    "postgresql" if journal_dsn else "sqlite",
                    recovery["checked"], recovery["unresolved_remaining"],
                    recovery["integrity"]["ok"], recovery["safe_to_submit"],
                )
                if recovery["unresolved_remaining"] or not recovery["integrity"]["ok"]:
                    log.error(
                        "ORDER JOURNAL HAS UNRESOLVED/INVALID RECORDS: no automatic retry; "
                        "manual reconciliation required"
                    )
            except Exception as journal_exc:
                log.error(
                    "PERSISTENT ORDER JOURNAL RECOVERY FAILED: %s; no automatic retry",
                    type(journal_exc).__name__,
                )
    if args.symbols.strip():
        symbols = sorted(set(s.strip().upper() for s in args.symbols.split(",") if s.strip()))
        log.info("Using explicitly requested symbols: %d", len(symbols))
    else:
        # Automatic discovery is the default, even if --all-common-markets is omitted.
        symbols = discover_common_symbols(wallex, nobitex)
    if not symbols:
        parser.error("No valid symbols were provided or discovered")

    signal.signal(signal.SIGINT, _sig_handler)
    signal.signal(signal.SIGTERM, _sig_handler)
    log.info(
        "WALLEX/NOBITEX SCANNER [PAPER ONLY] markets=%d amount=%s USDT / %s Toman live_trading=DISABLED",
        len(symbols), args.amount, TRADE_AMOUNT_TOMAN,
    )
    execution_namespace = os.getenv("GITHUB_RUN_ID") or f"local-{int(time.time())}"
    scan_cycle = 0
    while _running:
        scan_cycle += 1
        execution_id = f"{execution_namespace}-{scan_cycle}"
        try:
            scan_diagnostics: list[dict] = []
            scan_stats: dict[str, int] = {}
            opportunities = scan_opportunities(
                wallex, nobitex, symbols, args.amount,
                quote_amount_toman=TRADE_AMOUNT_TOMAN, diagnostics=scan_diagnostics,
                scan_stats=scan_stats,
            )
            # Public market scanning must never require private account credentials.
            account_ok = False if PUBLIC_SCAN_ONLY else True
            wallex_balances, nobitex_wallets = {}, []
            if PUBLIC_SCAN_ONLY:
                log.info("PUBLIC SCAN ONLY: no private balance/order APIs called; no paper execution")
            else:
                # Authenticated read-only snapshots; failures disable paper execution this cycle.
                try:
                    wallex_balances = WallexAccount().balances()
                    log.info("WALLEX READ-ONLY BALANCES loaded")
                    log_balance_snapshot("wallex", wallex_balances)
                except Exception as account_exc:
                    account_ok = False
                    log.error("WALLEX BALANCE CHECK FAILED (read-only); paper execution disabled: %s",
                              _safe_account_error(account_exc))
                try:
                    nobitex_wallets = NobitexAccount().balances()
                    log.info("NOBITEX READ-ONLY WALLETS loaded")
                    log_balance_snapshot("nobitex", nobitex_wallets)
                except Exception as account_exc:
                    account_ok = False
                    log.error("NOBITEX WALLET CHECK FAILED (read-only); paper execution disabled: %s",
                              type(account_exc).__name__)
                if account_ok:
                    try:
                        open_order_guard = read_only_open_order_guard(
                            WallexAccount(), NobitexAccount()
                        )
                        if not open_order_guard["safe_to_proceed"]:
                            account_ok = False
                            log.error(
                                "OPEN-ORDER RECOVERY GUARD BLOCKED PAPER EXECUTION | "
                                "Wallex_open=%d Nobitex_open=%d reason=%s",
                                open_order_guard["wallex_open"],
                                open_order_guard["nobitex_open"],
                                open_order_guard["reason"],
                            )
                        else:
                            log.info("READ-ONLY OPEN-ORDER CHECK PASSED | no unresolved open orders")
                    except Exception as recovery_exc:
                        account_ok = False
                        log.error(
                            "OPEN-ORDER RECOVERY CHECK FAILED; paper execution disabled: %s",
                            _safe_account_error(recovery_exc),
                        )
                if account_ok:
                    log.info("READ-ONLY BALANCES AND OPEN-ORDER CHECK loaded for both exchanges")
                else:
                    log.error("ACCOUNT/ORDER RECOVERY CHECK FAILED; all opportunities are THEORETICAL ONLY")
            if not opportunities:
                log.info("No qualifying opportunities across %d markets", len(symbols))
            checked_count = 0
            balance_ready_count = 0
            theoretical_count = 0
            paper_attempt_count = 0
            paper_executed_count = 0
            balance_results: dict[str, tuple[bool, str]] = {}
            paper_results: dict[str, str] = {}
            # Check every qualifying opportunity, but cap paper execution per cycle.
            max_paper_attempts = 5
            for opportunity in opportunities:
                checked_count += 1
                amount = TRADE_AMOUNT_TOMAN if opportunity.quote_currency == "TOMAN" else args.amount
                balance_key = "|".join((
                    opportunity.symbol.upper(),
                    opportunity.buy_exchange.lower(),
                    opportunity.sell_exchange.lower(),
                ))
                if PUBLIC_SCAN_ONLY:
                    balance_results[balance_key] = (
                        False, "PUBLIC_SCAN_ONLY: private account access disabled"
                    )
                    paper_results[balance_key] = "NOT_RUN: PUBLIC_SCAN_ONLY"
                    theoretical_count += 1
                    log.info("PUBLIC SIGNAL ONLY %s: private account access disabled; no paper ledger or exchange order",
                             opportunity.symbol)
                    continue
                if not account_ok:
                    balance_results[balance_key] = (
                        False, "account API or open-order safety check failed"
                    )
                    paper_results[balance_key] = "NOT_RUN: account/open-order safety gate failed"
                    theoretical_count += 1
                    log.warning("THEORETICAL ONLY %s: account API unavailable; no paper ledger entry",
                                opportunity.symbol)
                    continue
                if _paper_virtual_inventory_enabled():
                    eligible = True
                    balance_reason = (
                        "VIRTUAL INVENTORY: synthetic quote funds on buy venue and "
                        "synthetic pre-funded base asset on sell venue; paper ledger only"
                    )
                    log.info("VIRTUAL INVENTORY PAPER-ONLY GATE ENABLED | %s", opportunity.symbol)
                else:
                    eligible, balance_reason = check_opportunity_balance(
                        opportunity, wallex_balances, nobitex_wallets, amount
                    )
                balance_results[balance_key] = (eligible, balance_reason)
                if not eligible:
                    paper_results[balance_key] = "NOT_RUN: balance gate blocked"
                    theoretical_count += 1
                    log.info("THEORETICAL ONLY %s buy=%s sell=%s: %s",
                             opportunity.symbol, opportunity.buy_exchange,
                             opportunity.sell_exchange, balance_reason)
                    continue
                balance_ready_count += 1
                if paper_attempt_count >= max_paper_attempts:
                    paper_results[balance_key] = "NOT_RUN: per-cycle paper execution cap"
                    log.info("PAPER EXECUTION CAP reached; balance-qualified opportunity %s not executed this cycle",
                             opportunity.symbol)
                    continue
                log.info("BALANCE GATE PASSED %s: %s", opportunity.symbol, balance_reason)
                paper_attempt_count += 1
                if opportunity.quote_currency == "TOMAN":
                    result = execute_fiat_paper_opportunity(
                        opportunity, TRADE_AMOUNT_TOMAN, execution_id=execution_id
                    )
                    if result.get("executed"):
                        paper_results[balance_key] = "PAPER_RECORDED"
                        paper_executed_count += 1
                        log.info(
                            "FIAT PAPER %s buy=%s sell=%s gross=%.2f fees=%.2f slippage=%.2f transfer=%.2f net=%.2f Toman daily_net=%.2f trades=%d duplicate=%s",
                            opportunity.symbol, opportunity.buy_exchange, opportunity.sell_exchange,
                            result.get("gross_pnl_toman", 0.0), result.get("fees_toman", 0.0),
                            result.get("slippage_cost_toman", 0.0), result.get("transfer_cost_toman", 0.0),
                            result.get("paper_pnl_toman", 0.0), result.get("daily_pnl_toman", 0.0),
                            result.get("trade_count", 0), result.get("duplicate", False),
                        )
                    else:
                        paper_results[balance_key] = "NOT_RECORDED: " + str(result.get("error", "unknown reason"))[:180]
                        log.warning("FIAT PAPER execution skipped for %s: %s",
                                    opportunity.symbol, result.get("error", "unknown reason"))
                    continue
                result = execute_opportunity(
                    opportunity, False, risk, args.amount, execution_id=execution_id
                )
                if result.get("executed"):
                    paper_results[balance_key] = "PAPER_RECORDED"
                    paper_executed_count += 1
                    log.info(
                        "PAPER %s buy %s %.8g / sell %s %.8g / paper_pnl=%.8g quote fees=%.8g duplicate=%s",
                        opportunity.symbol, opportunity.buy_exchange, opportunity.buy_price,
                        opportunity.sell_exchange, opportunity.sell_price,
                        result.get("paper_pnl_quote", 0.0), result.get("fees_quote", 0.0),
                        result.get("duplicate", False),
                    )
                else:
                    paper_results[balance_key] = "NOT_RECORDED: " + str(result.get("error", "unknown reason"))[:180]
                    log.warning("PAPER execution skipped for %s: %s",
                                opportunity.symbol, result.get("error", "unknown reason"))
            log.info(
                "OPPORTUNITY CYCLE SUMMARY | markets_requested=%d qualifying_opportunities=%d "
                "minimum_blocked=%d minimum_unknown=%d orderbooks_attempted=%d "
                "orderbooks_received=%d invalid_orderbooks=%d wallex_empty=%d wallex_wide=%d "
                "wallex_locked=%d wallex_recovery_failed=%d nobitex_empty=%d "
                "nobitex_wide=%d nobitex_locked=%d stats_divergence=%d "
                "stale_nobitex=%d depth_ineligible=%d below_min_profit=%d "
                "stale_wallex=%d balance_ready=%d theoretical=%d paper_attempts=%d "
                "paper_executed=%d paper_cap=%d virtual_inventory=%s",
                scan_stats.get("symbols_requested", len(symbols)), checked_count,
                scan_stats.get("minimum_blocked", 0), scan_stats.get("minimum_unknown", 0),
                scan_stats.get("orderbooks_attempted", 0), scan_stats.get("orderbooks_received", 0),
                scan_stats.get("invalid_orderbooks", 0),
                scan_stats.get("wallex_empty", 0), scan_stats.get("wallex_wide", 0),
                scan_stats.get("wallex_locked", 0), scan_stats.get("wallex_recovery_failed", 0),
                scan_stats.get("nobitex_empty", 0), scan_stats.get("nobitex_wide", 0),
                scan_stats.get("nobitex_locked", 0), scan_stats.get("stats_divergence", 0),
                scan_stats.get("stale_nobitex", 0),
                scan_stats.get("depth_ineligible", 0), scan_stats.get("below_min_profit", 0),
                scan_stats.get("stale_wallex", 0), balance_ready_count, theoretical_count,
                paper_attempt_count, paper_executed_count, max_paper_attempts,
                _paper_virtual_inventory_enabled(),
            )
            try:
                from live.opportunity_notify import notify_opportunities
                rate_source = "نوبیتکس"
                try:
                    # Only Wallex and Nobitex are permitted project data sources.
                    usdt_toman_rate = nobitex.get_usdt_toman_rate()
                    log.info("USDT/Toman conversion rate obtained from Nobitex public orderbook: %.2f Toman", usdt_toman_rate)
                except Exception as rate_exc:
                    usdt_toman_rate = None
                    http_status = getattr(rate_exc, "code", None)
                    # Include a bounded, single-line public error detail so rate-source
                    # failures can be diagnosed without exposing request headers/secrets.
                    rate_error_detail = str(rate_exc).replace(chr(10), " ").replace(chr(13), " ")[:300]
                    log.warning(
                        "Nobitex USDT/Toman rate unavailable; no third-exchange fallback is permitted: exception=%s http_status=%s detail=%s",
                        type(rate_exc).__name__,
                        http_status if http_status is not None else "n/a",
                        rate_error_detail or "no_detail",
                    )
                notify_opportunities(
                    opportunities, usdt_toman_rate=usdt_toman_rate, rate_source=rate_source,
                    rejected_diagnostics=scan_diagnostics,
                    balance_results=balance_results,
                    paper_results=paper_results,
                )
            except Exception as exc:
                log.warning("Opportunity notifier unavailable; scan continues: %s", type(exc).__name__)
        except Exception:
            log.exception("Scan failed")
        if args.once:
            break
        for _ in range(max(3, args.interval)):
            if not _running:
                break
            time.sleep(1)
    log.info("Scanner stopped")


if __name__ == "__main__":
    main()
