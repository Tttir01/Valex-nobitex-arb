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
