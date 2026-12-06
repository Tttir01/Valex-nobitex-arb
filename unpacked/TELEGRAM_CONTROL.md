# Telegram control panel — deployment model

## Current runtime status

The market scanner and scheduled Telegram notifications run through GitHub Actions.
GitHub-hosted Actions runners are temporary jobs: they cannot keep a Telegram
long-polling process alive between jobs. Therefore the persistent bottom keyboard
worker in `live/telegram_control.py` is **not running continuously**, and its
buttons/commands are not currently available as a live control panel.

The repository currently contains a Python long-polling worker only. A webhook
adapter has **not** been implemented or deployed. Do not configure a Telegram
webhook for this bot while using the polling worker: Telegram does not allow
`getUpdates` polling and a webhook to operate simultaneously.

This project does not require Termux. Do not install or run it.

## Owner-only access lock

When the polling worker is deployed on a persistent host, it authorizes controls
only when all checks pass:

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

## What remains before live Telegram controls

A separate webhook-based adapter or a persistent worker host must be deployed.
For a free serverless option, the adapter can validate Telegram updates and
dispatch the existing read-only GitHub Actions workflow. That adapter is not
part of this PR and is not yet active. The Python polling worker must not be
started at the same time as a webhook integration.

The current workflow can continue sending scheduled reports independently of
the control-panel deployment.


## Cloudflare webhook deployment

For the no-Termux Telegram control bridge, use [`deploy/cloudflare-telegram-worker/README.md`](../deploy/cloudflare-telegram-worker/README.md). GitHub Actions is the scanner runtime; the Worker validates owner-only Telegram commands and dispatches/cancels only the read-only scanner workflow. Cloudflare deployment and encrypted secrets still require the account owner to complete the dashboard setup.
