# Koyeb Telegram webhook bridge

A small Node.js web service for the Valex/Nobitex Telegram control panel. It replaces
GitHub Actions long polling for Telegram updates. The scanner itself remains in
GitHub Actions.

## Safety

- Only the configured private Telegram chat and owner user ID can control the bot.
- `/myid` is available in private chat for initial ID discovery.
- Scanner dispatch targets only `.github/workflows/arbitrage-autonomous-agent.yml`.
- Real trading remains locked; this service never submits exchange orders.
- Stop cancels scanner workflow runs only, not exchange orders.

## Deploy on Koyeb

Create a **Web Service** from this repository and select branch
`feat/koyeb-telegram-webhook`. Set the service root directory to
`deploy/koyeb-telegram-bridge` if the dashboard offers that setting; otherwise
configure the build/run commands for this subdirectory.

- Build command: leave empty (no dependencies).
- Run command: `npm start`
- Exposed port: `8000`, protocol HTTP
- Health check path: `/health`
- Instance: Free Web Service for initial testing (one per organization).

Add these environment variables/secrets in Koyeb:

| Name | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Bot token from BotFather (Secret) |
| `WEBHOOK_SECRET` | Random 32–64 character secret, letters/digits/_/- (Secret) |
| `TELEGRAM_CHAT_ID` | Your private Telegram chat ID |
| `TELEGRAM_OWNER_USER_ID` | Your Telegram user ID |
| `GITHUB_TOKEN` | Fine-grained token, this repository only, Actions read/write (Secret) |
| `GITHUB_REPOSITORY` | `Tttir01/Valex-nobitex-arb` |
| `GITHUB_REF` | `main` |
| `TELEGRAM_WEBHOOK_URL` | `https://YOUR-SERVICE.koyeb.app/telegram/webhook` |

The service calls Telegram `setWebhook` automatically on startup when the token,
webhook URL, and webhook secret are configured. No token-bearing URL needs to be
opened or pasted into chat.

After deployment, open `https://YOUR-SERVICE.koyeb.app/health`; it should return
JSON with `"ok":true`. Then send `/start` to the bot.

## Important Koyeb free-tier limits

Koyeb's Free Web Service scales to zero after one hour without incoming traffic.
A Telegram webhook request can wake it, but the first response may be delayed by
cold start. Free instances are for testing/hobby use, not production guarantees.
The free instance cannot run as a Worker Service and cannot disable scale-to-zero.

## Polling conflict

Telegram does not allow `getUpdates` polling and webhooks to be active at the same
time. Once this Koyeb service is deployed and webhook registration succeeds,
disable the schedule for `.github/workflows/telegram-github-poller.yml` in GitHub
Actions. Keep the scanner workflow enabled.
