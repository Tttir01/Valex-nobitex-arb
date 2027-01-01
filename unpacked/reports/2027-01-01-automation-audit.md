# Automation audit — 2027-01-01

Scope: Tttir01/Valex-nobitex-arb, branch fix/wallex-triangle-freshness-paper; Wallex and Nobitex only. READ-ONLY/PAPER. No order submission, cancellation, transfer, live enablement, main update, or merge.

## Current GitHub evidence
- Branch search confirms fix/wallex-triangle-freshness-paper exists.
- Compare main...branch: ahead=399, behind=0; base/merge-base SHA 7761e4081b9d8df52bd494520a47a12b2aa6ea65.
- The branch-search connector returns branch names only, not the branch tip SHA. Therefore this audit does not claim the exact current branch HEAD.
- Exact validation evidence exists for SHA 802d4acc6e268205e88af52e47101b1540117982: Push run 52950949459, job 163940190847, conclusion success.
- Job log: 309 tests in 6.765s, OK (skipped=1); imports OK; Wallex BTCUSDT and Nobitex BTCUSDT public REST smoke PASS.
- Artifact 18322679012, python-validation-report, not expired at retrieval; digest sha256:833cdfee0a52091f08d4c2d552d9729df2eb1df7156da07c1522545393daa557.
- Run 52950949459 is Python Validation, not an autonomous market scan. No current-turn exact-tip cross-exchange plus separate single-exchange scan evidence was obtained.

## Independent activities performed
1. Refreshed branch existence using GitHub branch search — target returned.
2. Compared main to target branch — 399 ahead, 0 behind; main/merge-base recorded.
3. Fetched commit 802d4acc metadata and diff — it adds only the prior run-13 audit report.
4. Queried push Actions for SHA 802d4acc — run 52950949459 found, completed success.
5. Queried schedule Actions for SHA 802d4acc — no run returned.
6. Queried workflow_dispatch/push evidence separately — only Python Validation is evidenced for this SHA; no autonomous scanner run.
7. Retrieved job steps for 163940190847 — checkout, Python setup, secret-presence check, dependency install, read-only endpoint auth, compile/tests/imports/API smoke, artifact upload succeeded; failure-only gates skipped.
8. Retrieved full job log — 309 tests, one skipped; smoke checked only BTCUSDT public endpoints and is not a full-market scan.
9. Retrieved artifact metadata — ID 18322679012, 272 bytes, expiry 2027-01-14, digest recorded above.
10. Inspected test-python.yml — push includes the feature branch and unpacked/**; SUPABASE_TEST_DB_URL is passed to validation, operational DSN is not passed to offline unit tests.
11. Inspected arbitrage-autonomous-agent.yml — cross-exchange and single-exchange scan steps are separate; workflow has push path filters, schedule, and manual dispatch.
12. Inspected exchanges.py — Wallex bulk gate requires HTTP 200, explicit Cache MISS, finite nonnegative age/elapsed and sum <=180s; this bounds HTTP/cache age, not exchange-side book timestamp.
13. Inspected freshness regression tests — covers all-three-leg freshness, >180s rejection, unavailable/non-finite timestamps, expansion and hard cap.
14. Inspected PostgreSQL triangle store — validates exactly three legs and finite positive trade totals, uses a shared advisory transaction lock and row lock, checks replay consistency, and writes legs/risk/events transactionally.
15. Inspected PostgreSQL integration script — uses SUPABASE_TEST_DB_URL, verifies ordered three filled rows, duplicate replay and rollback; this current-turn audit did not execute it against a dedicated DB.
16. Inspected Telegram outbox — multipart chunk validation and integer checkpoint checks fail closed; crash after Telegram accepts a chunk but before checkpoint persistence can duplicate that chunk.
17. Reviewed artifact/log warning — GitHub runner reports Node 20 deprecation for checkout/setup-python/upload-artifact actions; non-blocking in this run but should be scheduled for action-version maintenance.

## Release blockers
- Exact branch tip SHA is not exposed by the branch-search response; compare confirms ancestry but not the tip hash.
- Validation PASS is proven on SHA 802d4acc, not asserted for any later tip.
- PostgreSQL integration remains unproven on a dedicated test database in this audit; one optional DB test was skipped.
- No exact-tip autonomous cross-exchange scan and separate Wallex/Nobitex single-exchange scans are evidenced.
- Historical unresolved exchange-order journal records remain a blocker pending authorized read-only reconciliation.
- Keep safe_to_submit=false; do not mutate or retry unresolved journal entries automatically.

## Next actions
1. Obtain the exact branch ref SHA from a Git ref endpoint and pin all evidence to it.
2. Confirm the dedicated test DSN is configured without printing its value.
3. Execute isolated order-journal PostgreSQL integration.
4. Execute rollback-only three-leg PostgreSQL integration and verify replay.
5. Run the exact-tip autonomous cross-exchange scan in READ-ONLY/PAPER.
6. Run Wallex single-exchange scan separately on the same SHA.
7. Run Nobitex single-exchange scan separately on the same SHA.
8. Audit every qualifying opportunity and stale/cache-hit rejection in the artifacts.
9. Reconcile historical unresolved records read-only and verify durable state across independent runners.
10. Run the exact-tip WebSocket probe and Telegram recipient-side delivery reconciliation.

Disposition: partial verification only; no release approval.
