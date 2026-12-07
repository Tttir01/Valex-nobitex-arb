# Wallex / Nobitex arbitrage scanner

## Current state
- Extracted project sources are under this directory.
- The scanner defaults to PAPER mode and never submits orders.
- Live order execution is intentionally blocked: the original private order endpoints, signing, order-status parsing, partial-fill handling, balance reconciliation and cross-exchange asset transfer process were not validated.
- Compare only markets with the same quote asset and denomination. Defaults are BTCUSDT and ETHUSDT; do not compare IRT and TMN/Rial/Toman prices as if they were identical.

## Run on Python 3.10+
```bash
cd unpacked
python -m compileall -q .
PYTHONPATH=. python -m unittest discover -s tests -v
PYTHONPATH=. python -m live.run_live --once
```

For continuous PAPER scanning:
```bash
PYTHONPATH=. python -m live.run_live --interval 10
```

## Configuration
Copy `.env.example` to `.env` on the machine running the bot and adjust public scanner settings. Keep all real credentials only in the local `.env`; never commit them. Public order-book scanning does not require API keys.

## Before any real trading
Do not use `--live`. A real arbitrage transaction needs both exchange balances, market precision/minimum order sizes, account-specific fees, valid authenticated API methods, reliable order/fill reconciliation, partial-fill and cancellation handling, and a funded transfer/settlement plan. The current program intentionally refuses live orders until these are implemented and verified.


## Authenticated read-only account test
After configuring read-only API credentials in your local `.env`, run:
```bash
PYTHONPATH=. python -m live.check_accounts
```
This prints wallet balances and currently open orders from both exchanges. It never places or cancels orders. See [ACCOUNT_CONNECTION.md](ACCOUNT_CONNECTION.md) for credential-safety instructions.


## Persistent exchange-order journal (read-only reconciliation foundation)

The separate `live.exchange_order_store.ExchangeOrderStore` uses SQLite (WAL + FULL synchronous mode) to persist order intents, exchange order IDs, cumulative fills, terminal state, and an append-only event history. It is separate from the paper ledger and never submits or cancels orders.

Use a path on a durable local disk or persistent volume, not an ephemeral GitHub Actions runner:
Set `EXCHANGE_ORDER_DB_PATH` in the long-running service environment to the mounted-volume path, for example `EXCHANGE_ORDER_DB_PATH=/var/lib/valex-arb/exchange-orders.sqlite3`. The scanner now runs read-only startup reconciliation against this database when `PUBLIC_SCAN_ONLY=false`. If the variable is absent, startup recovery is explicitly reported as unavailable; it does not silently create a misleading production journal on an ephemeral runner.

```python
from live.exchange_order_store import ExchangeOrderStore, reconcile_order_by_client_id
from live.account import WallexAccount, NobitexAccount

store = ExchangeOrderStore("/var/lib/valex-arb/exchange-orders.sqlite3")
```

The journal API supports:
- `register_intent(...)`: persist a unique client order intent before any future order submission is implemented.
- `begin_submission(...)`: atomically consume that intent once, before a future network call. Reusing the same client ID after a timeout, restart, partial fill, or quarantine is blocked; reconcile by read-only lookup instead.
- `reconcile_order_by_client_id(...)`: query the existing read-only status methods and persist the response.
- `mark_lookup_failed(...)`: quarantine a record after a timeout or failed lookup.
- `list_unresolved()`: list intents that are open, partial, quarantined, or otherwise not conclusively terminal.
- `integrity_check()`: verify SQLite integrity and quantity invariants.

For Nobitex, a known numeric exchange order ID is preferred for status lookup. Falling back to `clientOrderId` is only a lookup aid; it is not treated as guaranteed recovery. Unknown states, failed lookups, fill regressions, and ID conflicts fail closed. No retry is authorized by the journal.

**Important:** this journal is currently a tested foundation, not an enabled live-order workflow. The GitHub Actions runner is ephemeral, so its filesystem cannot serve as the durable production database. Live trading remains hard-disabled until the order submission/recovery lifecycle is separately verified and connected to persistent storage.
