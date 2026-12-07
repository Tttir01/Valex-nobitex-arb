# Cloudflare Telegram control bridge (free tier)

This is the no-Termux control path. Cloudflare Workers receives Telegram webhooks;
the Worker validates the private owner identity and dispatches the existing
read-only GitHub Actions scanner. GitHub Actions remains the scanner runtime.

## What it does

- Persian persistent Telegram keyboard: status, immediate scan, paper scan,
  paper-mode status, stop scanner, menu, and locked real-trading notice.
- Allows commands only from the exact configured private chat ID and Telegram
  user ID. Groups and all other accounts are ignored.
- Starts only `.github/workflows/arbitrage-autonomous-agent.yml` on the configured
  branch.
- Stop cancels active runs of that scanner workflow only. It does not cancel
  exchange orders.
- Live trading, order placement, cancellation, transfer, and withdrawal remain
  disabled in the scanner.

## Deploy on Cloudflare

1. Sign in to Cloudflare and open **Workers & Pages**.
2. Create a Worker named `valex-nobitex-telegram-control`.
3. Replace its starter code with `deploy/cloudflare-telegram-worker/src/index.js`.
4. In Worker **Settings → Variables and Secrets**, add these as encrypted secrets:
   - `TELEGRAM_BOT_TOKEN`: the bot token from BotFather.
   - `WEBHOOK_SECRET`: a random 32–64 character secret using letters, digits,
     underscore, and hyphen.
   - `GITHUB_TOKEN`: a fine-grained GitHub token restricted to this repository,
     with **Actions: Read and write** permission. It is used only to dispatch and
     cancel the scanner workflow and read its run status.
   - `TELEGRAM_CHAT_ID`: your private Telegram chat ID.
   - `TELEGRAM_OWNER_USER_ID`: your personal Telegram user ID.
   - `GITHUB_REPOSITORY`: `Tttir01/Valex-nobitex-arb`.
   - `GITHUB_REF`: `feat/telegram-inline-controls`.
5. Deploy the Worker and copy its public `workers.dev` URL.
6. Set the Telegram webhook from a trusted local terminal or API client. Replace
   placeholders locally; never paste the bot token or webhook secret into chat:

```bash
curl -sS -X POST "https://api.telegram.org/bot<YOUR_BOT_TOKEN>/setWebhook" \
  -d "url=<YOUR_WORKER_URL>" \
  -d "secret_token=<YOUR_WEBHOOK_SECRET>" \
  -d 'allowed_updates=["message"]'
```

7. Verify the webhook without revealing the bot token:
```bash
curl -sS "https://api.telegram.org/bot<YOUR_BOT_TOKEN>/getWebhookInfo"
```
Do not share the returned token-bearing URL or any secret values.

## First-time owner ID setup

If you do not know your IDs, temporarily leave `TELEGRAM_CHAT_ID` and
`TELEGRAM_OWNER_USER_ID` unset, deploy, and send `/myid` to the bot in a private
chat. Copy the two IDs into the matching Worker secrets, then redeploy. Until
both IDs are set, no control command except private `/myid` is authorized.

## GitHub token safety

Create the token with the narrowest available repository scope and only Actions
read/write permission. Do not use a classic token with broad account access.
Store it only as a Cloudflare encrypted secret; never commit it or send it here.

## Limits and honest status

- This Worker is not deployed by a Git commit. The Cloudflare dashboard deployment
  and secret setup must be completed by the account owner.
- GitHub Actions starts a scan asynchronously. The bot acknowledges dispatch;
  it does not claim the scan has completed until GitHub reports a finished run.
- GitHub-hosted runner timing and queue delays still apply.
- Cloudflare free-tier quotas and GitHub Actions usage limits apply.
- The Telegram Worker does not route exchange traffic through an Iran IP and does
  not bypass exchange restrictions.
