# Telegram persistent bottom-keyboard control worker

The scanner sends reports from GitHub Actions. Button callbacks require a separate
always-on worker; a scheduled or one-shot job cannot receive callbacks continuously.

## Owner-only access lock

The worker authorizes a command or button only when **all three** checks pass:

1. Telegram chat ID exactly matches `TELEGRAM_CHAT_ID`.
2. Telegram sender's personal user ID exactly matches `TELEGRAM_OWNER_USER_ID`.
3. The chat type is `private`; groups and supergroups are always denied.

Both allowlist values are mandatory for controls. If either is missing, the worker
runs in onboarding-only mode: it answers private `/myid` requests but denies every
control action. No other user can obtain the control keyboard or invoke scan/stop
commands. The harmless `/myid` command returns only the caller's own chat/user IDs
and never grants control access.

### Set your owner IDs

1. Start the worker with `TELEGRAM_BOT_TOKEN` configured. If the two owner IDs are not yet set, it starts in onboarding-only mode.
2. Open the bot in a **private** Telegram conversation and send `/myid`.
3. Put the returned chat ID in `TELEGRAM_CHAT_ID`.
4. Put the returned personal account ID in `TELEGRAM_OWNER_USER_ID`.
5. Store both as private deployment secrets; never commit them.
6. Restart the worker. Send `/start`; only the configured owner receives the bottom control keyboard. Before both IDs are set, all controls remain denied.

## Run the control worker

From the `unpacked/` directory on a persistent host:

```bash
PYTHONPATH=. python -m live.telegram_control
```

Required environment variables:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `TELEGRAM_OWNER_USER_ID`
- `WALLEX_API_KEY` and `NOBITEX_API_KEY` for authenticated read-only checks
- `NOBITEX_API_PRIVATE_KEY` when required by the read-only Nobitex balance adapter

Only one process may poll `getUpdates` for a bot at a time. Do not run a second
poller or configure a webhook for the same bot.

## Persistent bottom keyboard and safety

- A persistent `ReplyKeyboardMarkup` stays visible at the bottom of the private Telegram chat (`is_persistent=true`, `one_time_keyboard=false`, `resize_keyboard=true`).
- Button labels arrive as ordinary text messages and route to the same handlers as `/status`, `/scan`, and `/stop`; slash commands remain supported.
- Status reports configured credentials and scan state, never credential values.
- Immediate scan / paper simulation forces `PAPER_MODE=true` and
  `ENABLE_LIVE_TRADING=false`.
- Emergency stop terminates only the scanner process started by this worker; it
  does not cancel exchange orders.
- The real-trading request button is informational and always denies activation.

Real trading remains hard-disabled in `unpacked/config.py`. This worker has no
exchange order-placement, cancellation, withdrawal, or transfer action.


## Android / Termux (free option)

See [`TERMUX_TELEGRAM.md`](TERMUX_TELEGRAM.md) for the full Android setup. After
installing Python dependencies and creating a private `unpacked/.env` file, start
from this directory with:

```bash
bash ./termux-start-telegram.sh
```

The launcher loads `.env`, forces paper mode, and starts the single long-polling
worker. `.env` and the polling offset are ignored by Git. Keep Termux exempt from
Android battery optimization if you want it to remain active in the background.
