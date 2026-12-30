# Exact-head technical audit — 2026-12-30

Scope: Wallex and Nobitex only; READ-ONLY / PAPER. No real order, cancel, transfer, withdrawal, or live enablement. Main was not changed and no merge was performed.

## Exact repository state
- Branch: fix/wallex-triangle-freshness-paper
- Audited HEAD: f1b1219e4b75109bcde45410f11f7ead0ec0c9eb
- Main: 7761e4081b9d8df52bd494520a47a12b2aa6ea65
- Compare: 392 ahead, 0 behind; merge base is main.
- HEAD commit: "Add exact-head technical audit for 2026-12-29" (parent a35063534836957f365352209fa5a2d5001bf16f); only file changed by that commit is this audit's predecessor, unpacked/reports/2026-12-28-branch-audit.md.
- Branch and main both report protected=false; required status checks are not enforced. This is a governance risk, not a code-test failure.

## Independently evidenced activities
1. Refreshed target branch ref directly: HEAD f1b1219e...; parent a3506353...
2. Refreshed main ref directly: unchanged SHA 7761e408...
3. Compared exact branch HEAD to main: 392 ahead / 0 behind. Compare enumerated the exchange, scanner, paper, risk, Telegram, workflow, SQL and test files.
4. Enumerated recent branch Actions runs. Exact HEAD has Python validation run 52508996392; no autonomous scan run is attached to this SHA.
5. Retrieved job 162449652306 steps: setup, checkout, Python, secret-presence check, dependency install, authenticated read-only endpoints, compile/tests/imports/REST smoke and artifact upload all completed; two conditional fail steps skipped as expected after success.
6. Read full job log: 309 tests in 6.606s; OK (skipped=1). Public REST smoke reported Wallex BTCUSDT PASS and Nobitex BTCUSDT PASS. This does not prove a full market scan or PostgreSQL integration.
7. Retrieved current-head artifact 18139243260 (python-validation-report), not expired at retrieval; SHA-256 46582f61ffbec9dc52563104edaee396eb043407032f45d02d06e151030cb571.
8. Audited unpacked/live/exchanges.py and unpacked/live/cycle.py: bulk Wallex requires HTTP 200, explicit Cache MISS and finite bounded age metadata; individual fallback rejects cache HIT/unknown and invalid books. Cross-exchange candidate freshness gate is 180 seconds. Unit tests cover >180s and missing/non-finite timestamps.
9. Audited unpacked/live/single_exchange_scan.py: Wallex single-book fallback uses isolated clients per symbol, bounded concurrency and explicit MISS checks; market-stat bid/ask divergence over 20% is rejected. Current validation log includes these regression tests.
10. Audited net-profit functions in unpacked/live/cycle.py: both-side fees, slippage allowance on spent+proceeds and transfer estimate are deducted; invalid/nonpositive inputs fail to negative infinity. This is an estimate, not realized profit.
11. Audited unpacked/live/triangle_paper_store_postgres.py and unpacked/sql/002_triangle_paper_journal.sql: exactly three normalized legs, all three existing rows must be filled for replay, advisory transaction lock serializes daily risk, ID collisions are rejected, and legs/risk/event writes share a transaction. Unit tests use a fake DB; live-schema integration remains unproven.
12. Audited Telegram paths and tests: multipart report chunks are checkpointed; malformed state fails closed; API retries explicit HTTP 429 only; ambiguous network failures are not retried because delivery may already have occurred. This is at-least-once with possible ambiguous delivery, not exactly-once.
13. Audited workflow trigger policy: arbitrage-autonomous-agent.yml has schedule and push path filters; scheduled Actions run only from the repository's default branch. The latest branch commit changes only an audit report, outside the workflow push path list. The separate single-exchange workflow's push trigger is main-only, with manual dispatch available. Therefore absence of a branch full-scan run is expected; no current-head scan may be inferred from main's scheduled runs.
14. Audited DELIVERY_CHECKLIST.md: its "Verified on branch snapshot" and test counts refer to older commit 763716dc... and older scanner evidence. It must not be treated as current-head evidence; this report supersedes its evidence date, not the checklist itself.

## Actions and artifact
- Exact-head Python validation: https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52508996392
- Job: 162449652306
- Artifact: https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52508996392/artifacts/18139243260

## Release blockers
- PostgreSQL idempotency and three-leg integration were not run against a separately configured SUPABASE_TEST_DB_URL on this exact head; one optional integration remains skipped.
- No full autonomous cross-exchange plus separate single-exchange scan is evidenced on exact HEAD.
- No consecutive exact-head scans against the same persistent state have been evidenced.
- Two earlier unresolved synthetic order-journal records remain quarantined pending read-only reconciliation; do not delete or rewrite automatically.
- Telegram live delivery acknowledgement has not been demonstrated.
- Branch protection and required checks are disabled.
- The WebSocket probe workflow exists, but current-head WebSocket health is not established by REST smoke.

## Next ten actions
1. Configure and verify a genuinely isolated SUPABASE_TEST_DB_URL without exposing its value.
2. Run fresh-process durable idempotency integration against that test DB.
3. Run rollback-only three-leg PostgreSQL integration and verify exactly three filled rows, duplicate replay, and rollback.
4. Run the autonomous cross-exchange scanner on the exact audited code revision in READ-ONLY/PAPER.
5. Run the single-exchange scan separately for Wallex and Nobitex.
6. Inspect both scan logs and artifacts; report every qualified candidate and every rejected stale/cache-hit candidate.
7. Verify bulk/single recovery freshness and market-stat consistency against live public REST data.
8. Run consecutive scans against the same durable state and verify idempotency/daily-loss persistence.
9. Reconcile the two quarantined journal records read-only; preserve them until independently explained.
10. Verify Telegram delivery acknowledgement and WebSocket probe; update the delivery checklist with exact-head evidence.

Disposition: Python validation PASS (309 tests, one skip). Full scanner, live-schema integration, repeated durable-state proof, Telegram delivery acknowledgement and release checklist are not complete. Keep READ-ONLY/PAPER; do not merge.
