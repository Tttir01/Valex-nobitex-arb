# Run 13 — GitHub evidence review (2026-12-31)

Scope: Tttir01/Valex-nobitex-arb, branch fix/wallex-triangle-freshness-paper; Wallex + Nobitex only. READ-ONLY/PAPER. No live order, cancel, transfer, withdrawal, main update, or merge.

## Exact evidence gathered
- Branch search confirms target branch exists.
- Compare main -> target branch: ahead=396, behind=0; main/merge base SHA 7761e4081b9d8df52bd494520a47a12b2aa6ea65. Compare response did not expose branch head SHA; no exact-current-tip claim is made.
- Last exact SHA with directly returned branch validation evidence: e7a64aad35c79dd5be1f868d7e0426d3aa479f42.
- Push validation run 52732381323 completed SUCCESS on e7a64aad; job 163204867096 completed SUCCESS.
- Schedule and workflow_dispatch lookups for e7a64aad returned no runs.
- Job log: 309 tests in 6.541s, OK (skipped=1); Wallex BTCUSDT and Nobitex BTCUSDT public REST smoke PASS; imports PASS.
- Artifact 18232563200 (python-validation-report), not expired at retrieval; SHA-256 a7cefc5ffe56308b2bffa65f875a69c6a62846ef0a85dcce3f3edd2bc4bc299f.
- Main scheduled/public scan runs are not evidence for the feature branch and are not attributed to it.

## Ten independent activities
1. Branch existence refreshed via GitHub branch search — target branch returned.
2. main/feature ancestry compared — 396 ahead, 0 behind; main SHA and merge base recorded.
3. Exact commit metadata/diff fetched for e7a64aad — commit adds the prior audit report; it is not the current tip.
4. Push Actions queried for e7a64aad — run 52732381323 found, completed success.
5. Schedule trigger queried independently — no run for e7a64aad.
6. workflow_dispatch queried independently — no run for e7a64aad.
7. Validation job steps retrieved — checkout, Python setup, secret-presence-only check, dependencies, authenticated read-only checks, compile/tests/imports/REST smoke, artifact upload succeeded; failure-only gates skipped.
8. Full validation log inspected — 309 tests, one skip; REST smoke is not a full market scan.
9. Artifact metadata/digest checked — artifact 18232563200 not expired at retrieval; digest recorded above.
10. Autonomous workflow YAML audited — schedule is attached to default-branch workflow; push is path-filtered; report-only commits do not trigger its path filters; cross-exchange and single-exchange scan steps are separate.
11. Bulk freshness helper inspected in unpacked/live/exchanges.py — requires HTTP 200, explicit Cache MISS, finite nonnegative age and elapsed metadata, sum <=180s; this is transport/cache age, not exchange-side book timestamp.
12. Freshness regression tests inspected — cover all-three-leg freshness, >180s rejection, unavailable/non-finite timestamps, candidate-window expansion and hard cap.
13. PostgreSQL three-leg integration script inspected — requires SUPABASE_TEST_DB_URL, uses a caller-owned transaction, verifies three ordered filled legs, duplicate replay and rollback. No current-turn execution of this DB integration is evidenced.
14. Workflow safety tests inspected — assert durable DB flags, separate cross/single scan steps and test-only DSN isolation.
15. PostgreSQL triangle store inspected — advisory transaction lock, exactly three legs, duplicate replay validation, shared daily risk state, loss limit, cooldown and atomic leg/risk/event writes.
16. Telegram outbox implementation inspected — multipart checkpoint validation and persistence exist; ambiguous network acceptance may duplicate an unconfirmed chunk; sender log is not recipient-side exactly-once proof.
17. Delivery checklist inspected — it contains historical evidence from older SHAs and explicitly requires exact-tip revalidation.

## Findings / release gates
- Python validation PASS is proven only on e7a64aad, not the current branch tip.
- No exact-current-tip autonomous cross-exchange scan and separate Wallex/Nobitex single-exchange scan are evidenced.
- PostgreSQL integration remains unproven on the exact current tip; the validation run has one skipped optional DB test.
- Two historical unresolved exchange-order journal records remain a hard blocker in prior evidence; no mutation or automatic retry is authorized.
- Do not use main-branch scanner runs as branch evidence.
- Keep PAPER/read-only and safe_to_submit=false until authorized read-only reconciliation and exact-tip validation.
- No exchange mutation, cancellation, transfer, live enablement, main update, or merge occurred.

## Next actions
1. Obtain exact current branch head SHA from the branch ref API and compare it with the audited SHA.
2. Verify the dedicated test DSN is configured without printing its value.
3. Run isolated order-journal integration on the dedicated test database.
4. Run rollback-only three-leg PostgreSQL integration and verify three rows, replay and rollback.
5. Run exact-tip autonomous cross-exchange scan in READ-ONLY/PAPER.
6. Run Wallex single-exchange scan separately on the same exact tip.
7. Run Nobitex single-exchange scan separately on the same exact tip.
8. Inspect logs/artifacts for every qualifying opportunity and all stale/cache-hit rejections.
9. Perform authorized read-only reconciliation of unresolved journal rows and consecutive durable-state scans.
10. Run exact-tip WebSocket probe and obtain Telegram recipient-side acknowledgement/reconciliation.

Disposition: partial verification only. No release approval.