# Technical review — 2026-12-29
## Wallex / Nobitex — READ-ONLY / PAPER only

Repository: Tttir01/Valex-nobitex-arb
Branch: fix/wallex-triangle-freshness-paper
Reviewed HEAD: a35063534836957f365352209fa5a2d5001bf16f
Main: 7761e4081b9d8df52bd494520a47a12b2aa6ea65

No order placement, cancellation, transfer, withdrawal, live-mode enablement, main update, or merge was performed.

## Ten independently evidenced activities

1. Refreshed target branch existence through GitHub branch search; target branch is present.
2. Compared branch to main using GitHub compare: ahead 391, behind 0; merge base is main. The comparison enumerated the changed files and identified scanner, exchange, Paper, risk, Telegram, workflow and test surfaces.
3. Queried push-event Actions for exact HEAD a3506353: Python validation Run 52278134220 completed success. Scheduled and workflow_dispatch lookups for this SHA returned no autonomous scanner run.
4. Enumerated validation Job 161671405578: checkout, Python setup, secret-presence check, dependency install, authenticated read-only endpoint check, compile/tests/imports/REST smoke and artifact upload all completed successfully.
5. Inspected full validation job log: 309 tests ran in 6.496s; result OK (skipped=1). Wallex BTCUSDT and Nobitex BTCUSDT public REST smoke both passed. One optional PostgreSQL integration remains skipped because a dedicated test DSN is not configured.
6. Verified current-head artifact 18043285702: python-validation-report, not expired at inspection; SHA-256 338438e92683e8766b7899b75cc7fd875400c9ecdb5b57228d804fd342ed6fd0.
7. Audited unpacked/live/exchanges.py: Wallex bulk eligibility requires HTTP 200, explicit cache MISS, finite nonnegative age/elapsed metadata and combined age <=180s. HTTP Date is not an exchange-side book event timestamp. Individual depth rejects cache HIT; missing cache metadata is not proof of freshness.
8. Audited unpacked/live/cycle.py and unpacked/tests/test_wallex_triangle_freshness.py: cross-exchange freshness gate is 180 seconds; tests cover all-three-leg freshness, 200-second stale rejection, unavailable and non-finite timestamps, candidate-window expansion and hard cap.
9. Audited unpacked/live/triangle_paper_store_postgres.py and workflow safety tests: exactly three normalized legs, transaction-level locking, execution-ID collision/replay protection, daily-loss and cooldown checks, and atomic leg/risk/event writes are present. Tests assert separate cross/single scan steps and dedicated SUPABASE_TEST_DB_URL fixtures.
10. Audited unpacked/live/opportunity_notify.py: malformed multipart checkpoints and unreadable state fail closed; confirmed chunks are checkpointed; ambiguous network outcome can still duplicate one chunk (at-least-once, not exactly-once).

## Actions and release gates

- Exact-head Python Validation: https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52278134220
- Job: 161671405578
- Artifact: 18043285702
- Main comparison: https://github.com/Tttir01/Valex-nobitex-arb/compare/7761e4081b9d8df52bd494520a47a12b2aa6ea65...a35063534836957f365352209fa5a2d5001bf16f

Release gates still open:
1. Configure a genuinely separate SUPABASE_TEST_DB_URL and run the skipped PostgreSQL integration suite.
2. Obtain a full autonomous cross-exchange and single-exchange scan on the current exact HEAD; no scheduled or workflow_dispatch scan was found for a3506353.
3. Run consecutive scans against the same durable PostgreSQL state to prove cross-run persistence.
4. Keep the two previously identified synthetic unresolved order-journal records quarantined; reconcile read-only and do not delete/rewrite automatically.
5. Diagnose Wallex individual-book recovery and market-stat divergence without relaxing freshness/cache gates.
6. Verify WebSocket operation with its dedicated probe workflow; current-head REST smoke does not prove WebSocket health.
7. Preserve per-leg freshness <=180s, cache HIT/unknown rejection, fail-closed behavior, three-leg atomicity, idempotency and daily loss guard.

Disposition: current-head Python Validation passed (309 tests, one optional PostgreSQL skip). No full autonomous scan on this exact HEAD is evidenced. Delivery criteria are not all met. Keep READ-ONLY/PAPER and do not merge into main.
