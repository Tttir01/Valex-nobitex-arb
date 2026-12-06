# Telegram control panel — deployment model

## Important runtime limitation

The market scanner and scheduled Telegram notifications run through GitHub Actions.
GitHub-hosted Actions runners are temporary jobs: they cannot keep a Telegram
long-polling process alive between jobs. Therefore the persistent bottom keyboard
worker in `live/telegram_control.py` is **not running on GitHub Actions**, and its
buttons/commands will not be handled continuously by the scheduled scanner.

This project does not require Termux. Do not install or run it.

## Owner-only access lock

When the control worker is deployed on a supported always-available webhook or
worker host, it authorizes controls only when all checks pass:

1. Telegram chat ID exactly matches `TELEGRAM_CHAT_ID`.
2. Sender's personal Telegram user ID exactly matches `TELEGRAM_OWNER_USER_ID`.
3. The chat type is `private`; groups and supergroups are denied.

Both owner IDs are mandatory. Without them, the worker permits only private
`/myid` onboarding and denies all controls. Never commit the bot token or API keys.

## Current free operation

- Scheduled read-only market scans and Telegram reports: GitHub Actions.
- Manual inspection and workflow runs: GitHub Actions page for this repository.
- Paper mode is enforced for scans; live order placement, cancellation, transfer,
  and withdrawal remain disabled.
- No Termux, paid VPS, paid Render service, or other repository is required.

## Telegram control worker

The Python polling worker is retained as application code for a future webhook or
persistent-host deployment, but it is not started by GitHub Actions. Only one
poller may use a bot token at a time; do not start another poller while a webhook
is configured.
