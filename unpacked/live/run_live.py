"""
Entry point for the live arbitrage cycle.

Usage:
  python -m live.run_live                    # paper (default)
  python -m live.run_live --live             # real orders
  python -m live.run_live --symbols BTC,ETH --amount 100
"""

from __future__ import annotations

import argparse
import logging
import signal
import time
from datetime import datetime

from live.cycle import scan_opportunities, execute_opportunity
from live.exchanges import WallexClient, NobitexClient
from live.risk import RiskManager
from config import (
    SCAN_INTERVAL,
    DEFAULT_SYMBOLS,
    TRADE_AMOUNT_USDT,
    MAX_DAILY_LOSS,
    MAX_CONCURRENT_ORDERS,
    COOLDOWN_SECONDS,
    STOP_ON_LOSS,
    PAPER_MODE,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(name)-16s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("live.run")

_running = True


def _sig_handler(sig, frame):
    global _running
    log.info("Signal %s – stopping after current cycle", sig)
    _running = False


def main() -> None:
    p = argparse.ArgumentParser(description="BitPin arbitrage bot")
    p.add_argument("--live", action="store_true",
                   help="Place real orders (default: paper)")
    p.add_argument("--symbols", type=str,
                   default=",".join(DEFAULT_SYMBOLS),
                   help="Comma-separated symbols")
    p.add_argument("--amount", type=float, default=TRADE_AMOUNT_USDT,
                   help="USDT per trade")
    p.add_argument("--interval", type=int, default=SCAN_INTERVAL,
                   help="Seconds between scans")
    args = p.parse_args()

    live = args.live and not PAPER_MODE
    symbols = [s.strip().upper() for s in args.symbols.split(",")]

    risk = RiskManager(
        max_daily_loss=MAX_DAILY_LOSS,
        max_concurrent=MAX_CONCURRENT_ORDERS,
        cooldown_s=COOLDOWN_SECONDS,
        stop_on_loss=STOP_ON_LOSS,
    )

    wallex = WallexClient()
    nobitex = NobitexClient()

    signal.signal(signal.SIGINT, _sig_handler)
    signal.signal(signal.SIGTERM, _sig_handler)

    mode = "LIVE" if live else "PAPER"
    log.info("=== BitPin Arbitrage  [%s]  symbols=%s  amount=%.2f USDT ===",
             mode, symbols, args.amount)

    cycle_n = 0
    while _running:
        cycle_n += 1
        log.info("-- cycle %d @ %s --", cycle_n,
                 datetime.now().strftime("%H:%M:%S"))
        try:
            opps = scan_opportunities(wallex, nobitex, symbols)
            if not opps:
                log.info("no opportunities")
            for opp in opps[:3]:
                result = execute_opportunity(opp, live, risk,
                                             amount_usdt=args.amount)
                if result.get("executed"):
                    log.info("DONE %s  P&L %+.2f",
                             result.get("symbol"), result.get("pnl", 0))
                elif result.get("paper"):
                    log.info("[PAPER] %s  est %+.2f%%",
                             result.get("symbol"), result.get("est_pct", 0))
                elif "error" in result:
                    log.warning("ERR %s", result["error"])
        except Exception:
            log.exception("cycle %d error", cycle_n)

        if datetime.now().hour == 0 and datetime.now().minute < 1:
            risk.reset_daily()

        slept = 0
        while slept < args.interval and _running:
            time.sleep(1)
            slept += 1

    log.info("=== stopped after %d cycles ===", cycle_n)


if __name__ == "__main__":
    main()