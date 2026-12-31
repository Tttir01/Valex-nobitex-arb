# Automation review — 2026-12-31 (READ-ONLY/PAPER)

Scope: Tttir01/Valex-nobitex-arb, branch fix/wallex-triangle-freshness-paper; Wallex and Nobitex only. No live order, cancellation, transfer, withdrawal, or live-mode change. Main was not modified and no merge was performed.

## Exact repository state
- Branch ref SHA: e7a64aad35c79dd5be1f868d7e0426d3aa479f42.
- Main SHA: 7761e4081b9d8df52bd494520a47a12b2aa6ea65.
- GitHub compare: 394 ahead, 0 behind; merge base is main.
- Branch tip commit: docs: record exact-head scheduled technical review 2026-12-30.
- Exact-tip Python validation: run 52732381323, push event, completed success; job 163204867096.
- No schedule or workflow_dispatch run is attached to this exact branch SHA. No Autonomous scan on this exact SHA is evidenced.

## Ten independently evidenced activities
1. Refreshed the target branch ref directly; verified exact SHA e7a64aad.
2. Refreshed main independently; verified SHA 7761e408.
3. Compared branch to main; confirmed 394 ahead / 0 behind and reviewed the changed-file inventory.
4. Read the exact tip commit metadata/diff; it adds the 2026-12-30 exact-head audit report only.
5. Queried branch-specific Actions runs; latest exact-tip run is Python validation 52732381323, not Autonomous.
6. Queried exact-tip run events separately: push returned the Python run; schedule and workflow_dispatch returned no runs.
7. Retrieved validation job steps 163204867096; setup, checkout, secret-presence check, dependency install, authenticated read-only endpoint check, compile/tests/imports/REST smoke and artifact upload succeeded; conditional fail steps skipped after successful checks.
8. Retrieved validation logs; 309 tests ran in 6.541s, OK (skipped=1). Wallex BTCUSDT and Nobitex BTCUSDT public REST smoke both PASS. This is not a full market scan.
9. Retrieved validation artifact 18232563200 (python-validation-report), 272 bytes, not expired at retrieval; SHA-256 a7cefc5ffe56308b2bffa65f875a69c6a62846ef0a85dcce3f3edd2bc4bc299f.
10. Retrieved latest scheduled Autonomous run 52867390150 and verified it ran on main SHA 7761e408, not the feature branch. Job 163663972826 completed success; artifact 18290060018 was uploaded.
11. Audited scheduled Autonomous logs: 153 offline tests passed; persistent order-journal recovery checked 2 records, found 2 unresolved, integrity_ok=true, safe_to_submit=false. No automatic retry was performed.
12. Audited cross-exchange scan output in that main run: 293 markets; invalid books were rejected fail-closed; ONETMN was suppressed as stale (age 8084 seconds) despite an estimated 2.5240% signal; opportunity summary checked=0, balance_ready=0, theoretical=0, paper_attempts=0, paper_executed=0.
13. Audited separate single-exchange scan in that main run: Wallex accepted_books=370, qualified=0; Nobitex accepted_books=580, qualified=0. This is main-run evidence only, not feature-branch evidence.
14. Audited the latest scheduled public market scan 52891675537 on main: a public theoretical signal was logged, but PUBLIC SCAN ONLY disabled private account access and paper execution; summary theoretical=1, paper_attempts=0, paper_executed=0. A malformed ZRXUSDT Wallex book was rejected.
15. Audited Telegram logs: scheduled Autonomous reported Telegram send success; public scan reported one qualifying fresh alert. This proves the run's send path returned success, not recipient-side exactly-once delivery.
16. Audited exchanges.py: Wallex bulk snapshot requires HTTP 200, explicit Cache MISS, finite nonnegative age metadata, and upper-age plus request elapsed <=180 seconds; docstring distinguishes transport age from exchange book timestamp.
17. Audited cycle.py: cross-exchange book validation rejects empty/locked/crossed/wide books; trade timestamp gate rejects ages outside -30..180 seconds. Estimated net profit deducts fee, slippage and transfer assumptions; it is not realized PnL.
18. Audited single_exchange_scan.py: Wallex bulk/fallback freshness and market-stat consistency checks are separate from the cross-exchange scan. Nobitex bulk books expose lastUpdate in milliseconds; freshness is evaluated per book.
19. Audited triangle_paper_store_postgres.py and SQL migration 002: exactly three ordered legs, transactional leg/risk/event writes, advisory lock and duplicate replay checks. The exact-tip PostgreSQL integration was not demonstrated.
20. Audited test_paper_store_idempotency.py and test_triangle_paper_postgres_integration.py: both require SUPABASE_TEST_DB_URL; the integration fixture uses a caller-owned transaction and rollback. No operational database fallback is permitted.
21. Audited opportunity_notify.py: multipart outbox checkpoints confirmed chunks; malformed state fails closed. Ambiguous network outcomes can still duplicate a chunk after a crash before checkpoint persistence.
22. Audited branch workflow triggers: Python validation listens to unpacked/** on the feature branch. Autonomous workflow has path-filtered push triggers; schedule runs on the repository default branch (main), so main scheduled results cannot be attributed to the feature SHA.

## Current Actions evidence
- Feature-branch exact-tip Python: https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52732381323 — SUCCESS, 309 tests, one skipped.
- Feature-branch Autonomous failure on older SHA e07e13d: https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52250208861 — missing SUPABASE_TEST_DB_URL; idempotency step failed; three-leg integration and single-exchange scan skipped.
- Main scheduled Autonomous: https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52867390150 — SUCCESS on main SHA only; unresolved journal blocks submission.
- Main scheduled public market scan: https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52891675537 — SUCCESS on main SHA only; theoretical signal did not lead to paper execution.

## Release blockers
- No full Autonomous scan is evidenced on exact feature-branch SHA e7a64aad.
- Dedicated SUPABASE_TEST_DB_URL PostgreSQL idempotency and rollback-only three-leg integration have not passed on exact feature-branch SHA.
- Two unresolved durable order-journal records remain quarantined; no mutation or automatic retry is allowed.
- No consecutive exact-branch scans against the same durable DB state are evidenced.
- No exact-branch current WebSocket probe is evidenced.
- No recipient-side Telegram delivery acknowledgement or exactly-once guarantee is evidenced.
- Main scheduled run success is not a feature-branch release pass.

## Next ten actions
1. Provide/verify a dedicated isolated SUPABASE_TEST_DB_URL without exposing its value.
2. Run fresh-process order-journal idempotency integration against that test DB.
3. Run rollback-only three-leg PostgreSQL integration and verify exactly three filled rows, duplicate replay and rollback.
4. Execute Autonomous READ-ONLY/PAPER against the exact feature-branch tip.
5. Inspect exact-tip cross-exchange logs and all qualified/rejected opportunities.
6. Run Wallex single-exchange scan separately and inspect every qualifying opportunity.
7. Run Nobitex single-exchange scan separately and inspect every qualifying opportunity.
8. Verify per-book timestamp freshness, Cache MISS behavior and Bulk/Single fallback parity; reject stale or unknown cache status.
9. Perform read-only reconciliation of the two quarantined journal records and repeat scans against the same durable state.
10. Run the feature-branch WebSocket probe and verify Telegram delivery/reconciliation evidence.

Disposition: Keep READ-ONLY/PAPER. No live order, cancel, transfer, withdrawal or live enablement. Do not merge. Operational delivery criteria are not met.
