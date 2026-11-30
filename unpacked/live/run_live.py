"""Safe scanner entry point. Real trading is deliberately blocked pending API validation."""
from __future__ import annotations
import argparse,logging,signal,time
from live.cycle import scan_opportunities,execute_opportunity
from live.exchanges import WallexClient,NobitexClient
from live.risk import RiskManager
from config import (SCAN_INTERVAL,DEFAULT_SYMBOLS,TRADE_AMOUNT_USDT,
 MAX_DAILY_LOSS,MAX_CONCURRENT_ORDERS,COOLDOWN_SECONDS,STOP_ON_LOSS,PAPER_MODE)

logging.basicConfig(level=logging.INFO,
 format="%(asctime)s %(name)-16s %(levelname)-7s %(message)s",datefmt="%H:%M:%S")
log=logging.getLogger("live.run")
_running=True
def _sig_handler(sig,frame):
 global _running
 _running=False
 log.info("Stopping after current scan (signal %s)",sig)

def main():
 p=argparse.ArgumentParser(description="Wallex/Nobitex arbitrage scanner")
 p.add_argument("--live",action="store_true",help="Request live mode (currently safety-locked)")
 p.add_argument("--symbols",default=",".join(DEFAULT_SYMBOLS))
 p.add_argument("--amount",type=float,default=TRADE_AMOUNT_USDT)
 p.add_argument("--interval",type=int,default=SCAN_INTERVAL)
 p.add_argument("--once",action="store_true",help="Run one scan and exit")
 args=p.parse_args()
 if args.amount<=0: p.error("--amount must be positive")
 if args.live:
  log.error("LIVE MODE BLOCKED: API/auth/order lifecycle have not been validated. Use paper scan only.")
  raise SystemExit(2)
 symbols=[s.strip().upper() for s in args.symbols.split(",") if s.strip()]
 if not symbols: p.error("At least one symbol is required")
 risk=RiskManager(MAX_DAILY_LOSS,MAX_CONCURRENT_ORDERS,COOLDOWN_SECONDS,STOP_ON_LOSS)
 wallex,nobitex=WallexClient(),NobitexClient()
 signal.signal(signal.SIGINT,_sig_handler); signal.signal(signal.SIGTERM,_sig_handler)
 log.info("WALLEX/NOBITEX SCANNER [PAPER ONLY] symbols=%s amount=%s",symbols,args.amount)
 while _running:
  try:
   opps=scan_opportunities(wallex,nobitex,symbols,args.amount)
   if not opps: log.info("No qualifying opportunities")
   for opp in opps[:5]:
    result=execute_opportunity(opp,False,risk,args.amount)
    if result.get("executed"):
     log.info("PAPER %s buy %s %.8g / sell %s %.8g / paper_pnl=%.8g quote fees=%.8g duplicate=%s",
      opp.symbol,opp.buy_exchange,opp.buy_price,opp.sell_exchange,opp.sell_price,
      result.get("paper_pnl_quote",0.0),result.get("fees_quote",0.0),result.get("duplicate",False))
    else:
     log.warning("PAPER execution skipped for %s: %s",opp.symbol,result.get("error","unknown reason"))
   # Notifications are informational only and cannot place or modify orders.
   try:
    from live.opportunity_notify import notify_opportunities
    notify_opportunities(opps)
   except Exception as exc:
    log.warning("Opportunity notifier unavailable; scan continues: %s", type(exc).__name__)
  except Exception:
   log.exception("Scan failed")
  if args.once: break
  for _ in range(max(3,args.interval)):
   if not _running: break
   time.sleep(1)
 log.info("Scanner stopped")

if __name__=="__main__": main()
