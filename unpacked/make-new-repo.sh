#!/usr/bin/env bash
# Builds a standalone new repo containing the live arbitrage system,
# then pushes it to a GitHub remote you create with `gh repo create`.
set -euo pipefail

REPO_NAME="bitpin-arbitrage-live"
OUT_DIR="$HOME/$REPO_NAME"
REMOTE_REPO="Tttir01/${REPO_NAME}"   # must match the repo you made on GitHub

# ── 0. prerequisites ─────────────────────────────────────────────
command -v gh >/dev/null || { echo "gh (GitHub CLI) is required: https://cli.github.com"; exit 1; }
[ -d "./live" ]     || { echo "./live folder not found in current dir"; exit 1; }
[ -f "./config.py" ] || { echo "./config.py not found in current dir"; exit 1; }

# ── 1. fresh standalone tree ────────────────────────────────────
rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR/live"
cp -r "./live/." "$OUT_DIR/live/"
cp "./config.py" "$OUT_DIR/config.py"

# ── 2. support files ────────────────────────────────────────────
cat > "$OUT_DIR/.gitignore" <<'EOF'
.env
__pycache__/
*.pyc
venv/
*.db
*.sqlite3
logs/
EOF

cat > "$OUT_DIR/.env.example" <<'EOF'
WALLEX_API_KEY=
WALLEX_SECRET=
NOBITEX_API_KEY=

MIN_PROFIT_PCT=0.3
FEE_BUY=0.002
FEE_SELL=0.002
SLIPPAGE_BPS=5
TRANSFER_COST=0.001
TRADE_AMOUNT_USDT=100
SCAN_INTERVAL=10
DEFAULT_SYMBOLS=BTC,ETH

MAX_DAILY_LOSS=500000
MAX_CONCURRENT_ORDERS=2
COOLDOWN_SECONDS=30
STOP_ON_LOSS=true
PAPER_MODE=true
EOF

cat > "$OUT_DIR/requirements.txt" <<'EOF'
python-dotenv
EOF

cat > "$OUT_DIR/README.md" <<'EOF'
# BitPin Arbitrage Live (Wallex + Nobitex)

Paper-by-default cross-exchange arbitrage bot. Go live only after verifying
each exchange's private order endpoints against their official API docs.

## Quick start
    python3 -m venv venv && source venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env   # fill in your API keys
    python -m live.run_live            # paper mode
    python -m live.run_live --live     # real orders (PAPER_MODE must be false)

## systemd (see bitpin-arb.service in this repo)
Keep `.env` out of git — it is ignored via `.gitignore`.
EOF

# systemd unit ships in the repo for reference; deploy to /etc on the VPS.
cat > "$OUT_DIR/bitpin-arb.service" <<'EOF'
[Unit]
Description=BitPin Arbitrage Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/opt/bitpin-arbitrage-live
ExecStart=/opt/bitpin-arbitrage-live/venv/bin/python -m live.run_live
Environment=PAPER_MODE=true
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

# ── 3. init + commit + push ──────────────────────────────────────
cd "$OUT_DIR"
git init -q
git add -A
# safety: never commit a real .env if one slipped in
git rm -f --cached .env 2>/dev/null || true
git commit -q -m "Initial live arbitrage system (paper by default)"
git branch -M main
git remote add origin "https://github.com/${REMOTE_REPO}.git"
git push -u origin main

echo "Done: pushed to ${REMOTE_REPO}"
echo "Next: clone on your VPS, create .env, test paper mode, then enable live."
EOF