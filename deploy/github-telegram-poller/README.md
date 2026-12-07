# GitHub Actions Telegram polling fallback

This alternative needs no Cloudflare, Termux, VPS, or paid hosting. GitHub Actions polls Telegram using getUpdates on a five-minute schedule and processes the existing Persian reply-keyboard commands.

## Setup
- Keep repository Actions secrets TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.
- Add TELEGRAM_OWNER_USER_ID as a repository Actions secret. After the workflow is enabled, send /myid in the bot's private chat; the bot replies with both IDs. /myid does not grant control access.
- Telegram must be in polling mode. If a webhook was previously registered, getUpdates returns a conflict. Remove that webhook before using this poller. Do not run a webhook and this poller for the same bot simultaneously.

## Activation
The workflow is scheduled from the repository default branch after this change is merged there. It can also be run manually from Actions after merge.

## Timing and safety
- GitHub's five-minute schedule is best-effort and may be delayed; this is not instant control.
- Each run polls for up to 225 seconds.
- Status reads scanner workflow runs. Scan commands dispatch only the existing read-only scanner. Stop cancels only scanner workflow runs.
- Real trading remains locked. No order placement, exchange-order cancellation, transfer, or withdrawal is implemented.
- The polling offset is stored in state/telegram-update-offset.txt to avoid processing old messages again.
