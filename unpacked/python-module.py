# ── live trading ──────────────────────────────────────────────
WALLEX_API_KEY     = os.getenv("WALLEX_API_KEY", "")
WALLEX_SECRET      = os.getenv("WALLEX_SECRET", "")
NOBITEX_API_KEY    = os.getenv("NOBITEX_API_KEY", "")

WALLEX_ORDER_PATH  = os.getenv("WALLEX_ORDER_PATH", "/v2/orders")
NOBITEX_ORDER_PATH = os.getenv("NOBITEX_ORDER_PATH", "/v3/orders")

MIN_PROFIT_PCT     = float(os.getenv("MIN_PROFIT_PCT", "0.3"))
FEE_BUY            = float(os.getenv("FEE_BUY", "0.002"))
FEE_SELL           = float(os.getenv("FEE_SELL", "0.002"))
SLIPPAGE_BPS       = float(os.getenv("SLIPPAGE_BPS", "5"))
TRANSFER_COST      = float(os.getenv("TRANSFER_COST", "0.001"))
TRADE_AMOUNT_USDT  = float(os.getenv("TRADE_AMOUNT_USDT", "100"))
FILL_TIMEOUT_S     = int(os.getenv("FILL_TIMEOUT_S", "300"))
SCAN_INTERVAL      = int(os.getenv("SCAN_INTERVAL", "10"))
DEFAULT_SYMBOLS    = os.getenv("DEFAULT_SYMBOLS", "BTC,ETH").split(",")

MAX_DAILY_LOSS     = float(os.getenv("MAX_DAILY_LOSS", "500000"))
MAX_CONCURRENT_ORDERS = int(os.getenv("MAX_CONCURRENT_ORDERS", "2"))
COOLDOWN_SECONDS   = int(os.getenv("COOLDOWN_SECONDS", "30"))
STOP_ON_LOSS       = os.getenv("STOP_ON_LOSS", "true").lower() == "true"
PAPER_MODE         = os.getenv("PAPER_MODE", "true").lower() == "true"