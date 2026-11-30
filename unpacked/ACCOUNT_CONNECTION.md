# Authenticated account connection — read-only stage

This stage adds authenticated, read-only access:
- Wallex: `GET /v1/account/balances`, `GET /v1/account/openOrders`, `GET /v1/account/orders/{clientOrderId}`.
- Nobitex: `GET /users/wallets/list`, `GET /market/orders/list`, and read-only `POST /market/orders/status`.

No order placement, cancellation, withdrawal, or transfer is exposed by this module.
Wallex authentication uses the API key header documented by Wallex. Nobitex uses
`Authorization: Token ...`.

## Credentials
Create API keys with **read-only permissions only** for the first connection test.
Put them in a local `.env` file beside the app (never in GitHub):
```env
WALLEX_API_KEY=your_read_only_wallex_key
NOBITEX_API_KEY=your_read_only_nobitex_token
```
Do not send API keys or tokens in this chat. Do not enable trading permissions yet.

## Run local tests
```bash
cd unpacked
PYTHONPATH=. python -m unittest discover -s tests -v
```

## Live account check
The account check can only be completed after the user configures the two credentials
on the machine running the bot. A green unit-test result is not proof that a real
account authenticated successfully. Compare free/locked balances and open orders
against each exchange's own website before proceeding.

## Remaining gated work
Authenticated order creation and cancellation must be implemented and tested separately
against each exchange's current API contract, with market precision/minimum-notional
checks, idempotent client IDs, partial-fill reconciliation, cancel-race handling,
and a durable local order journal. Real trading remains disabled.
