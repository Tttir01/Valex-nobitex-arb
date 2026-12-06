#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -f ".env" ]; then
  echo "فایل .env وجود ندارد."
  echo "ابتدا اجرا کن: cp .env.example .env && nano .env"
  exit 1
fi

# Load local secrets without printing them. .env values should be plain or
# single/double quoted shell-compatible assignments.
set -a
# shellcheck disable=SC1091
. ./.env
set +a

if [ -z "${TELEGRAM_BOT_TOKEN:-}" ]; then
  echo "TELEGRAM_BOT_TOKEN در فایل .env تنظیم نشده است."
  exit 1
fi

export PAPER_MODE=true
export ENABLE_LIVE_TRADING=false
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"

echo "پردازشگر تلگرام در حالت امن/فقط شبیه‌سازی اجرا می‌شود."
echo "برای توقف، Ctrl+C را بزن."
exec python -m live.telegram_control
