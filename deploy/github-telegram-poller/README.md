# GitHub Actions Telegram polling fallback

This is the no-Cloudflare, no-Termux control path. GitHub Actions polls Telegram using getUpdates every five minutes and processes the existing Persian reply-keyboard commands.

## Requirements

- Keep the existing repository Actions secrets: TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.
- Add TELEGRAM_OWNER_USER_ID as a repository Actions secret. To obtain it, send /myid to the bot in a private chat after this workflow is enabled; the poller replies with both IDs. The /myid command does not grant control access.
- Telegram must be in polling mode. If a webhook was previously registered, Telegram getUpdates returns a conflict; remove the old webhook before enabling this poller. Do not run a webhook worker and this poller for the same bot at the same time.

## Activation

The workflow is part of the existing feature branch and PR. It becomes scheduled from the repository's default branch only after the PR is merged. No Cloudflare account or paid hosting is required.

## Timing and safety

- GitHub scheduled workflows run on a best-effort basis; the schedule is every five minutes and can be delayed by GitHub.
- The poller checks for updates for up to 225 seconds per run.
- Status reads GitHub Actions runs. Scan commands dispatch only the existing read-only scanner workflow. Stop cancels only scanner workflow runs.
- Real trading remains locked. The live-trading button only returns a lock notice.
- No exchange order placement, order cancellation, transfer, or withdrawal is implemented.
- The polling offset is stored in state/telegram-update-offset.txt and committed by the workflow so old button messages are not processed repeatedly.
