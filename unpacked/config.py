"""Central configuration. Live trading is fail-closed until exchange APIs are verified."""
from __future__ import annotations
import os
from pathlib import Path

def _load_env_file() -> None:
    # Optional local .env only; never commit real credentials.
    for candidate in (Path(".env"), Path(__file__).resolve().parent / ".env"):
        if candidate.is_file():
            for raw in candidate.read_text(encoding="utf-8").splitlines():
                line=raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key,value=line.split("=",1)
                os.environ.setdefault(key.strip(),value.strip().strip('"').strip("'"))
            break
_load_env_file()

def _float(name, default):
    try: return float(os.getenv(name, str(default)))
    except (TypeError, ValueError): return float(default)
def _int(name, default):
    try: return int(os.getenv(name, str(default)))
    except (TypeError, ValueError): return int(default)
def _bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in ("1","true","yes","on")

WALLEX_API_KEY=os.getenv("WALLEX_API_KEY","")
NOBITEX_API_KEY=os.getenv("NOBITEX_API_KEY","")
# Legacy spot-order endpoints are documented with Authorization: Token.
# Keep this credential separate from the Ed25519 API key used by account.py.
NOBITEX_SPOT_TOKEN=os.getenv("NOBITEX_SPOT_TOKEN","")
NOBITEX_API_PRIVATE_KEY=os.getenv("NOBITEX_API_PRIVATE_KEY","")
WALLEX_BASE=os.getenv("WALLEX_BASE","https://api.wallex.ir")
NOBITEX_BASE=os.getenv("NOBITEX_BASE","https://apiv2.nobitex.ir")
WALLEX_DEPTH_PATH=os.getenv("WALLEX_DEPTH_PATH","/v1/depth")
NOBITEX_DEPTH_PATH=os.getenv("NOBITEX_DEPTH_PATH","/v3/orderbook")
HTTP_TIMEOUT=_int("HTTP_TIMEOUT",12)
SCAN_INTERVAL=max(3,_int("SCAN_INTERVAL",10))
MIN_PROFIT_PCT=_float("MIN_PROFIT_PCT",2.25)
FEE_BUY=_float("FEE_BUY",0.0025)
FEE_SELL=_float("FEE_SELL",0.0025)
SLIPPAGE_BPS=_float("SLIPPAGE_BPS",20)
TRANSFER_COST=_float("TRANSFER_COST",0.0)
DEFAULT_SYMBOLS=[s.strip().upper() for s in os.getenv("DEFAULT_SYMBOLS","BTCUSDT,ETHUSDT").split(",") if s.strip()]
TRADE_AMOUNT_USDT=_float("TRADE_AMOUNT_USDT",12)
TRADE_AMOUNT_TOMAN=_float("TRADE_AMOUNT_TOMAN",350_000)
MAX_DAILY_LOSS=_float("MAX_DAILY_LOSS",5.0)
MAX_DAILY_LOSS_TOMAN=_float("MAX_DAILY_LOSS_TOMAN",1_000_000.0)
MAX_CONCURRENT_ORDERS=max(1,_int("MAX_CONCURRENT_ORDERS",1))
COOLDOWN_SECONDS=max(0,_int("COOLDOWN_SECONDS",30))
STOP_ON_LOSS=_bool("STOP_ON_LOSS",True)
PAPER_MODE=_bool("PAPER_MODE",True)
PUBLIC_SCAN_ONLY=_bool("PUBLIC_SCAN_ONLY",False)
# Intentionally hard-disabled: private order endpoints/signatures in the uploaded
# project have not yet been validated against both exchanges.
# Hard safety lock: environment variables cannot enable real orders.
# Remove this lock only after both exchange order/auth contracts and recovery
# handling have been verified against the live APIs.
ENABLE_LIVE_TRADING=False
