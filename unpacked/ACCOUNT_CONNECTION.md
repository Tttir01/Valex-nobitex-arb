# Authenticated account connection — read-only stage

Nobitex authentication uses the Ed25519 API-key scheme:
- `Nobitex-Key`
- `Nobitex-Signature`
- `Nobitex-Timestamp`

Each request signs `timestamp + METHOD + path_with_query + raw_body`.
The private key is read only from the runtime environment and is never logged.

Read-only endpoints used:
- Wallex: balances and open orders.
- Nobitex: `POST /users/wallets/list`, `GET /market/orders/list?status=open`,
  and read-only `POST /market/orders/status`.

Only the read-only `READ` permission is required for this stage. Do not grant
`TRADE`, `WITHDRAW`, or transfer permissions.

GitHub Actions secrets (never commit credentials):
- `WALLEX_API_KEY`
- `NOBITEX_API_KEY` (public key)
- `NOBITEX_API_PRIVATE_KEY` (private key)

Nobitex API requests may be restricted to Iranian IP addresses. GitHub-hosted
runners may therefore fail at the network/geography layer even when signing is
correct. A failed remote check is not proof that the key is invalid.

No order placement, cancellation, withdrawal, or transfer is implemented here.
Real trading remains disabled.
