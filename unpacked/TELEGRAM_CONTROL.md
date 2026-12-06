# Telegram inline control worker

The scanner currently sends Telegram reports from GitHub Actions. GitHub Actions is
not a persistent Telegram update listener, so inline button callbacks require a
separate always-on worker process.

## Run the control worker

Run from the `unpacked/` directory on a persistent host:

```bash
PYTHONPATH=. python -m live.telegram_control
```

Required environment variables:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID` — only this chat is authorized to use commands and buttons
- `WALLEX_API_KEY` and `NOBITEX_API_KEY` are optional for status display; scan execution uses the same read-only credentials as the scanner
- `NOBITEX_API_PRIVATE_KEY` when required by the read-only Nobitex balance adapter

The worker uses Telegram long polling (`getUpdates`). Only one process may poll
updates for a bot at a time; do not run a second poller or configure a webhook for
the same bot while this worker is polling.

## Buttons

- **Status** reports configured credentials, paper-mode environment, and whether a
  Telegram-triggered scan is running. It never prints credentials.
- **Immediate scan / paper simulation** launches one scanner cycle with
  `PAPER_MODE=true`, `ENABLE_LIVE_TRADING=false`, and `PUBLIC_SCAN_ONLY=false`.
- **Emergency stop** terminates only the scanner process started by this worker.
  It does not cancel exchange orders.
- **Real trading request** is informational and always denied.

## Safety boundary

Real trading is hard-disabled in `unpacked/config.py`. The Telegram control worker
does not contain exchange order-placement, cancellation, withdrawal, or transfer
calls. The real-trading button cannot override this lock. The worker must be hosted
as a persistent service; a scheduled or one-shot GitHub Actions job cannot provide
reliable interactive button handling. No deployment is performed by this change.
