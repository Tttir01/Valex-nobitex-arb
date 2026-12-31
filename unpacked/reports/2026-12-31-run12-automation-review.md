# Scheduled technical review — 2026-12-31 (READ-ONLY/PAPER)

Scope: Wallex and Nobitex only. No live order, cancellation, transfer, withdrawal, live-mode enablement, main update, or merge.

## Fresh repository state
- Target branch exists: fix/wallex-triangle-freshness-paper.
- Main SHA: 7761e4081b9d8df52bd494520a47a12b2aa6ea65.
- Branch-name compare: 395 ahead / 0 behind; merge base is main.
- The latest previously audited exact branch SHA is e7a64aad35c79dd5be1f868d7e0426d3aa479f42 (394 ahead at that audit). The current compare reports one additional commit beyond that audited SHA; the compare wrapper did not expose the current head SHA. Therefore no exact-current-tip validation claim is made.
- Exact-SHA Python validation for e7a64aad: run 52732381323, push event, completed success; job 163204867096.
- Exact-SHA schedule and workflow_dispatch lookups returned no runs.
- Latest scheduled Autonomous run 52867390150 and public scan 52891675537 ran on main SHA 7761e408, not the feature branch.

## Independently evidenced activities
1. Refreshed target branch existence through GitHub branch search.
2. Refreshed main branch existence independently.
3. Compared main to feature branch: 395 ahead, 0 behind; reviewed per-file change inventory.
4. Read exact audited commit e7a64aad metadata and diff; it adds the 2026-12-30 run10 audit report.
5. Queried push Actions for e7a64aad: Python validation run 52732381323 returned.
6. Queried schedule and workflow_dispatch separately for e7a64aad: both returned no runs.
7. Retrieved validation job steps 163204867096: checkout, Python setup, secret-presence check, dependency install, authenticated read-only endpoint check, compile/tests/imports/REST smoke and artifact upload succeeded; conditional failure steps skipped after successful checks.
8. Retrieved validation logs: 309 tests in 6.541s, OK (skipped=1); Wallex BTCUSDT and Nobitex BTCUSDT public REST smoke PASS. This is not a full market scan.
9. Retrieved validation artifact 18232563200: python-validation-report, 272 bytes, not expired at retrieval; SHA-256 a7cefc5ffe56308b2bffa65f875a69c6a62846ef0a85dcce3f3edd2bc4bc299f.
10. Retrieved main Autonomous run 52867390150 job steps and logs: offline tests and both scan steps completed successfully on main only.
11. Audited main Autonomous order-journal recovery: checked=2, unresolved=2, integrity_ok=true, safe_to_submit=false; log explicitly prohibits automatic retry and requires manual reconciliation.
12. Audited main cross-exchange scan: markets=293; no qualifying opportunities; summary checked=0, balance_ready=0, theoretical=0, paper_attempts=0, paper_executed=0. Nobitex USDT/Toman rate unavailable; no third-exchange fallback was used.
13. Audited separate single-exchange scan from the same main run: Wallex accepted_books=370, qualified=0; Nobitex accepted_books=580, qualified=0. Near-miss examples remained below 2.25% net threshold.
14. Retrieved main public scan 52891675537 job steps and logs: theoretical signal BIOUSDT was reported, but PUBLIC SCAN ONLY disabled private account access and Paper execution; summary theoretical=1, paper_attempts=0, paper_executed=0. Malformed Wallex ZRXTMN and ZRXUSDT books were rejected fail-closed.
15. Audited Telegram logs: both main runs reported sender success; public scan reported qualifying=1, fresh_alerts=1. This is sender-path evidence only, not recipient-side exactly-once confirmation.
16. Audited current branch exchanges.py: Wallex bulk requires HTTP 200, explicit Cache MISS, finite nonnegative age metadata, and upper-age plus request elapsed <=180 seconds; transport age is distinguished from exchange-side book timestamp.
17. Audited cycle.py: finite trade-age gate -30..180 seconds; invalid, empty, locked/crossed, or wide books are rejected; estimated net profit includes fee/slippage/transfer assumptions and is not realized PnL.
18. Audited single_exchange_scan.py workflow separation and per-book freshness. The cross-exchange and single-exchange jobs remain distinct.
19. Audited triangle_paper_store_postgres.py and SQL migration 002: exactly three ordered legs, transaction-scoped leg/risk/event writes, advisory lock and duplicate replay checks.
20. Audited both PostgreSQL test scripts: they require SUPABASE_TEST_DB_URL and have no operational SUPABASE_DB_URL fallback. The three-leg integration fixture uses a caller-owned transaction and rollback.
21. Audited workflow safety regression tests: static checks require durable DB flags, separate scan steps, and test-database-only integration environment.
22. Audited opportunity_notify.py: multipart message splitting and checkpoints exist; malformed state fails closed; ambiguous send outcomes may duplicate a chunk if the process exits before checkpoint persistence.
23. Audited Autonomous workflow triggers: schedule runs on default branch; push triggers are path-filtered. A documentation-only branch commit does not trigger the Autonomous scan.
24. Reviewed DELIVERY_CHECKLIST.md: it explicitly warns that its prior evidence belongs to older snapshots and does not establish current-tip operational readiness.

## Current Actions evidence
- Feature branch exact audited SHA e7a64aad: Python validation run 52732381323 — SUCCESS, 309 tests, one skipped. https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52732381323
- Validation artifact 18232563200 (not expired at retrieval): https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52732381323/artifacts/18232563200
- Main scheduled Autonomous run 52867390150 — SUCCESS on main SHA only; two unresolved journal records block safe submission. https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52867390150
- Main scheduled public scan 52891675537 — SUCCESS on main SHA only; theoretical signal did not lead to Paper execution. https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/52891675537
- No running run was treated as successful.

## Release blockers
- Current branch head SHA is not exposed by the compare wrapper; the last exact audited SHA is one commit behind the current branch ref.
- No full Autonomous scan is evidenced on the exact current feature-branch tip.
- SUPABASE_TEST_DB_URL PostgreSQL idempotency and rollback-only three-leg integration have not passed on the exact current tip; the validation suite has one skipped integration test.
- Two durable order-journal records remain unresolved; no automatic retry, delete, or update is allowed.
- Main scheduled scan results cannot be attributed to the feature branch.
- No consecutive exact-branch scans against the same durable DB state are evidenced.
- No exact-current-tip WebSocket probe is evidenced.
- Telegram sender success is not recipient-side delivery acknowledgement.

## Next ten actions
1. Resolve the one-commit difference between last audited SHA and current branch ref; capture exact branch tip SHA.
2. Verify dedicated SUPABASE_TEST_DB_URL presence without printing its value.
3. Run isolated fresh-process order-journal idempotency integration on the test database.
4. Run rollback-only three-leg PostgreSQL integration and verify exactly three filled rows, duplicate replay, and rollback.
5. Execute Autonomous READ-ONLY/PAPER on the exact current feature-branch tip.
6. Inspect exact-tip cross-exchange logs, all qualifying opportunities, and stale/cache rejections.
7. Run Wallex single-exchange scan independently on the exact tip.
8. Run Nobitex single-exchange scan independently on the exact tip.
9. Perform read-only reconciliation of the two unresolved journal records and repeat scans against the same durable state.
10. Run exact-tip WebSocket probe and verify Telegram recipient-side delivery/reconciliation evidence.

Disposition: Keep READ-ONLY/PAPER. No live order, cancel, transfer, withdrawal, live enablement, main update, or merge. Operational release criteria are not met.
