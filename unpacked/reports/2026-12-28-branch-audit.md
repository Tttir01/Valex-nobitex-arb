# Technical review — 2026-12-28
## Wallex / Nobitex — READ-ONLY / PAPER only

Reviewed repository: `Tttir01/Valex-nobitex-arb`
Target branch: `fix/wallex-triangle-freshness-paper`
Reviewed head: `7f7680074db85f01e1e95fe12a94fc972cc205c5`
Main: `7761e4081b9d8df52bd494520a47a12b2aa6ea65`

No main update, merge, live order, cancellation, withdrawal, transfer, or secret disclosure was performed.

## 12 independently evidenced activities

1. **Branch existence refreshed:** GitHub branch search returned `fix/wallex-triangle-freshness-paper`.
2. **Ancestry compared:** GitHub compare main `7761e40` to reviewed head `7f76800` returned ahead 386, behind 0; merge base equals main.
3. **Exact-head CI queried:** push-event runs for `7f76800` returned Python validation Run `52096363938`, completed success.
4. **Exact Job enumerated:** Job `161086806870` completed success; checkout, Python setup, secret-presence check, dependency install, authenticated read-only checks, compile/tests/imports/REST smoke, and artifact upload all completed successfully.
5. **Validation logs inspected:** 308 tests ran in 6.378s, `OK (skipped=1)`; imports passed; Wallex BTCUSDT and Nobitex BTCUSDT public REST smoke both passed. The skipped test is optional PostgreSQL integration because a dedicated test DSN was not configured; it is not counted as a pass.
6. **Artifact metadata verified:** `python-validation-report`, artifact ID `17971041870`, not expired at inspection; SHA-256 `dd5738e5a633866516700277896277bd42adad846fc8e805bbc269d61c0fffbc`.
7. **Autonomous run freshness checked:** scheduled-event lookup for the same head returned no run. Therefore no full autonomous scan on this exact head is evidenced.
8. **Autonomous workflow configuration inspected:** `.github/workflows/arbitrage-autonomous-agent.yml` keeps cross-exchange and single-exchange scans as separate steps; live trading is explicitly false and durable database-required flags are set for their respective paper paths. It also restores/saves cache files; those caches are not proof of authoritative database durability.
9. **Three-leg Paper path inspected:** `unpacked/live/triangle_paper.py` routes to `PostgresTrianglePaperStore` when `TRIANGLE_PAPER_DB_REQUIRED=true`; otherwise it has a local JSON path. Workflow sets the required flag for the single-exchange triangle step.
10. **PostgreSQL atomicity and risk inspected:** `unpacked/live/triangle_paper_store_postgres.py` validates exactly three legs, takes a transaction advisory lock, locks the risk row, checks daily loss/cooldown and replay identity, then writes legs and risk state in one transaction. Unit tests in `test_triangle_paper_postgres.py` cover incomplete execution, replay, collisions, daily-loss block, cooldown, and exactly-three-leg constraints.
11. **Freshness and fail-closed code inspected:** `unpacked/live/exchanges.py` requires HTTP 200, explicit cache MISS, finite nonnegative age/elapsed metadata and combined age within 180s for Wallex bulk. `cycle.py` and `single_exchange_scan.py` reject stale/unavailable timestamps and individually verify fallback books. HTTP Date is transport metadata, not an exchange-side book event timestamp.
12. **Telegram outbox inspected:** `unpacked/live/opportunity_notify.py` rejects malformed chunk/checkpoint metadata and preserves the pending outbox. Its documented delivery guarantee remains at-least-once for an ambiguous unacknowledged chunk, not exactly-once.

## Evidence links

- Exact-head Validation: https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52096363938
- Job: `161086806870`
- Artifact: `17971041870`
- Main-to-head comparison: https://github.com/Tttir01/Valex-nobitex-arb/compare/7761e4081b9d8df52bd494520a47a12b2aa6ea65...7f7680074db85f01e1e95fe12a94fc972cc205c5
- Reviewed workflow: https://github.com/Tttir01/Valex-nobitex-arb/blob/fix/wallex-triangle-freshness-paper/.github/workflows/arbitrage-autonomous-agent.yml

## Open release gates

1. Configure a genuinely separate `SUPABASE_TEST_DB_URL` and execute the optional PostgreSQL integration tests; current Python Validation has one skip.
2. Obtain a full autonomous cross-exchange + single-exchange scan on the exact current branch HEAD and inspect its logs/artifact.
3. Run consecutive autonomous scans against the same durable PostgreSQL state to prove independent-run persistence.
4. Keep the two previously identified unresolved synthetic order-journal records quarantined; do not delete or rewrite them automatically. Reconcile read-only with exchange history and approve any cleanup plan separately.
5. Diagnose Wallex individual-book recovery and market-stat divergence without relaxing the cache/freshness gates.
6. Verify Wallex WebSocket operation independently; REST smoke does not prove WebSocket health.
7. Retain the 180-second per-leg freshness requirement, cache HIT/unknown rejection, fail-closed behavior, three-leg atomicity, idempotency and daily loss guard.
8. Review Telegram ambiguous-send reconciliation; do not claim exactly-once delivery.

## Disposition

Exact-head Python Validation passed on `7f76800`: 308 tests passed, one optional PostgreSQL test skipped, and both public REST smoke checks passed. No full autonomous scan was found for this exact head. Delivery criteria are therefore not all met. Keep READ-ONLY/PAPER, live trading disabled, unresolved journal records quarantined, and do not merge into main.
