# Delivery gate checklist — Wallex / Nobitex (READ-ONLY / PAPER)

This checklist is a release gate, not a claim that the system is production-ready.
Scope is limited to Wallex and Nobitex. Live order placement, cancellation, withdrawal,
and transfer remain disabled.

## Verified on branch snapshot 763716dc4a6dbf9cdd953a9f2436f998b8bbba64

The latest Python validation evidence below is from this head. The most recent full
scanner evidence is from the immediately preceding scanner head 0ef1c99fe99267571fe29d9115552e73e60988c4; it is intentionally not represented as a current-head scan.

- [x] Branch head is ahead of main; main remains unchanged.
- [x] Latest observed Python validation run completed successfully.
- [x] Python compileall and Telegram poller compile completed successfully.
- [x] Unit suite completed: 286 tests, OK.
- [x] Application imports completed successfully.
- [x] Public REST smoke checks returned usable BTCUSDT books from Wallex and Nobitex.
- [x] Wallex cached bulk snapshots are rejected unless HTTP 200, explicit Cache MISS,
      and bounded HTTP age metadata are present.
- [x] Individual Wallex fallback accepts only explicit Cache MISS and valid book payloads;
      unknown cache state, cache HIT, HTTP error, malformed/empty book fail closed.
- [x] Cross-exchange fallback is candidate-only and has a regression test.
- [x] Triangle freshness tests require all three legs to be fresh and reject ages over 180s.
- [x] Telegram retry policy retries explicit HTTP 429 only; ambiguous connection failures
      are not retried because delivery may already have occurred.
- [x] Persistent daily-risk state has restart and multi-process regression coverage.

## Latest operational evidence (2026-12-20 scanner run; prior head 0ef1c99)

- [x] Full autonomous READ-ONLY scanner workflow completed successfully:
      https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50670755025
- [x] Offline regression suite, durable paper journal audit, fresh-process retry
      idempotency check, rollback-only PostgreSQL three-leg integration fixture,
      cross-exchange scan, and separate single-exchange scan all completed successfully.
- [x] Cross-exchange scan examined 293 markets; 1 qualifying candidate passed gates
      and was recorded as PAPER using synthetic virtual inventory only.
- [x] That paper result was XMRTMN Wallex-to-Nobitex: gross 17,642.58 Toman,
      fees 1,794.11, slippage 1,435.29, transfer estimate 1,050.00,
      net 13,363.19 Toman. This is simulated, not withdrawable profit.
- [x] Two stale Wallex trade-activity candidates were suppressed (WLDUSDT 222.1s;
      ZILTMN 15,151s), including one whose estimated net was otherwise positive.
- [x] Cross-exchange diagnostics: 293 requested, 293 orderbooks received,
      34 invalid Wallex books (5 empty, 29 wide), 34 Wallex recovery failures,
      515 candidates below minimum profit.
- [x] Separate single-exchange scan: Wallex 342 accepted books / 0 qualified;
      Nobitex 574 accepted books / 0 qualified.
- [x] Paper triangle artifact remained empty for this run; no single-exchange
      triangle was recorded. Cross-exchange paper journal is a separate state path.

## Evidence limitations / still required before handoff

- [ ] Run the full multi-workflow operational suite on the current head, not only
      the Python validation workflow.
- [ ] Inspect current-head cross-exchange and each single-exchange scan artifacts/logs
      from the same execution window; do not infer market quality from unit tests.
- [ ] Demonstrate multiple consecutive scheduled runs with no stale/cache-hit
      opportunities and no unresolved execution state.
- [ ] Verify the deployed persistent PostgreSQL Paper journal is configured and
      passes its integration/idempotency audit in the intended runtime.
- [ ] Verify three-leg confirmation is atomic in the deployed journal and that
      partial/unknown outcomes cannot be recorded as completed.
- [ ] Verify daily-loss stop behavior against the deployed persistent store.
- [ ] Verify Telegram delivery/operational recovery with an observable delivery
      acknowledgement or an explicit operator reconciliation path; do not retry
      ambiguous sends automatically.
- [ ] Review all qualified opportunity reporting across cross-exchange and
      single-exchange paths, including pagination/chunking and cooldown behavior.
- [ ] Confirm runtime configuration is PAPER/READ-ONLY and that no trade, cancel,
      withdrawal, or transfer permission is granted.
- [ ] Complete operator runbook, rollback instructions, and final handoff review.

## Current observed Actions evidence

Run: https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50732753570
Head: 763716dc4a6dbf9cdd953a9f2436f998b8bbba64
Workflow: Python validation
Job: validate — completed / success (2026-12-21)
Evidence from job log: 286 unit tests passed in 7.420s; application imports passed;
Wallex BTCUSDT REST smoke PASS; Nobitex BTCUSDT REST smoke PASS.
Artifact: python-validation-report (ID 17408373838).

Wallex WebSocket probe on prior scanner head failed at the public depth-channel probe:
https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50670751959
REST bulk depth and recent-trades endpoints returned HTTP 200 / Cache MISS in that
probe, but the Socket.IO channel remains an operational limitation. A successful
REST smoke test does not establish a reliable WebSocket feed.

## Prior validation run

Run: https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50670754973
Head: 0ef1c99fe99267571fe29d9115552e73e60988c4
Workflow: Python validation
Job: validate — completed / success
Artifact: python-validation-report
Artifact report: compileall=0, poller compile=0, unit tests=0, imports=0,
API smoke=PASS, RESULT=PASS.

A successful Python validation run does not by itself satisfy the operational
multi-workflow, persistent-store, Telegram-delivery, or consecutive-run gates.


## Operational review record — 2026-12-21 (automation review)

Scope: this review did not change `main`, merge branches, place/cancel orders, transfer assets, or enable live trading. All exchange probes and scans referenced below are READ-ONLY/PAPER.

### Ten independent technical activities and evidence

1. **Branch/base integrity:** refreshed both refs. Review branch head was `7b3f648b5bcb99f55df02092b43b6e2568cdb181`; `main` remained `7761e4081b9d8df52bd494520a47a12b2aa6ea65`. Compare reported 330 commits ahead, zero behind. No merge performed.
2. **Commit-chain review:** inspected the latest eight branch commits. The latest two only refreshed this delivery checklist; the scanner implementation under review was last operationally exercised at `0ef1c99fe99267571fe29d9115552e73e60988c4`.
3. **Current-head Actions validation:** run [50753394346](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50753394346) completed successfully on the current head. Job `validate` passed; authenticated read-only order endpoint checks passed; Python compile/tests/imports and public REST smoke checks passed.
4. **Regression-suite log audit:** inspected job `156615242451` from run 50753394346. It reports 286 tests in 5.913 seconds, then Wallex BTCUSDT and Nobitex BTCUSDT REST smoke checks both PASS. This is test evidence, not proof of continuous production availability.
5. **Artifact verification:** confirmed run 50753394346 uploaded non-expired artifact `python-validation-report`, ID `17416799852`, SHA-256 `0d8e32abfe9c63576ce9b884ffdb9d2b1dedfba3cc92046cee932c5ebad7220d`.
6. **Telegram outbox regression audit:** reviewed `unpacked/live/opportunity_notify.py` and `unpacked/tests/test_opportunity_notify.py`. Test `test_multipart_failure_resumes_from_last_confirmed_chunk` passes and verifies the next attempt resumes after the confirmed first chunk. Ambiguous network acceptance can still duplicate the unconfirmed chunk because Telegram sendMessage has no idempotency key.
7. **Freshness/cache gate audit:** reviewed `unpacked/live/exchanges.py`, `unpacked/live/cycle.py`, `unpacked/live/single_exchange_scan.py`, and `unpacked/tests/test_wallex_triangle_freshness.py`. Bulk Wallex eligibility requires HTTP 200, explicit Cache MISS, and bounded response age; the triangle filter enforces <=180 seconds and rejects missing timestamps. Regression log confirms stale and cache-hit rejection tests pass.
8. **REST/fallback quality audit:** reviewed `unpacked/tests/test_wallex_fallback.py` and the scanner log from run 50670755025. Tests reject Cache HIT, unknown cache status, HTTP 503, invalid books, and empty catalogues. The run observed 342 accepted Wallex books and 574 accepted Nobitex books in the separate single-exchange scan; no single-exchange triangle qualified.
9. **Paper ledger/risk audit:** reviewed `unpacked/live/triangle_paper.py`, `unpacked/live/triangle_paper_store_postgres.py`, `unpacked/live/risk.py`, and tests `test_triangle_paper.py` / `test_paper_risk.py`. Tests cover exactly three legs, replay idempotency, interrupted-run recovery, projected daily-loss rejection, restart persistence, and concurrent execution. The successful scanner run 50670755025 completed the durable-journal audit, fresh-process idempotency check, and rollback-only three-leg PostgreSQL fixture.
10. **Operational scan/WebSocket evidence:** inspected jobs and logs for runs 50670755025 and 50670751959 plus artifact 17384835016. The scanner run succeeded on older commit 0ef1c99 and recorded one synthetic-inventory PAPER cross-exchange candidate (XMRTMN, estimated net 13,363.19 Toman), while suppressing two stale Wallex candidates. The same scan showed 34 invalid Wallex books (5 empty, 29 wide), and zero qualified single-exchange triangles on either venue. The separate WebSocket probe failed: Socket.IO polling returned HTTP 503 `no healthy upstream` for Engine.IO 3 and 4, while REST markets/depth/trades returned HTTP 200. This remains an operational blocker.

### Result and remaining release gates

- Current-head Python validation is green, but a full autonomous scanner run tied to current head `7b3f648...` was not found; the latest successful autonomous scanner run in this review is older (0ef1c99...).
- The older successful scan is evidence of one PAPER candidate only; it is not a current opportunity and is not withdrawable profit.
- WebSocket remains unavailable in the observed probe; REST is the currently evidenced data path.
- Repeated consecutive scheduled runs on current head, production persistence across independent runner executions, and operational Telegram delivery/recovery still require direct evidence.
- Live trading remains disabled. No order, cancellation, or transfer was attempted.


## Latest verification — 2026-12-21 (commit 18a9efa87b178a061337183aa93438c0f271c077)

- [x] Added regression test for a multipart Telegram report failing after 25 confirmed chunks out of 29; the next invocation must resume from chunk 26, then send the current scan report and clear the outbox.
- [x] Python validation run [50822898614](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50822898614) completed successfully on this exact commit.
- [x] Validation job reports 294 tests passed; authenticated Wallex and Nobitex READ-ONLY checks both PASS.
- [x] Heartbeat throttle restore and Telegram outbox restore steps completed successfully in the autonomous workflow.
- [ ] Autonomous scanner run [50822898627](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50822898627) was still in progress at the time of this update. Its market-scan, durable journal, and end-of-run diagnostics are not yet verified for this commit.
- [ ] Consecutive scheduled runs, production persistence, Telegram external delivery acknowledgement, and all other release gates above remain outstanding.
- No live orders, cancellations, withdrawals, or transfers were enabled or attempted. `main` remains unchanged.


## Current-head verification addendum — 2026-12-22 review

This addendum supersedes earlier "latest run" references above. Both workflows below ran on the same current branch head:
`c275ac6a1bd0e7321742018f9c0098a88c4b6e7f` (commit: "Align rejected-diagnostics test with Telegram report cap").
The `main` ref remains `7761e4081b9d8df52bd494520a47a12b2aa6ea65`.
The branch comparison reports 354 commits ahead and 0 behind.

### Ten independently checked activities

1. **Branch integrity and base comparison:** fetched both branch refs and compared `main...fix/wallex-triangle-freshness-paper`; no base change or merge was made.
2. **Latest commit review:** inspected commit `c275ac6`; its only changed file is `unpacked/tests/test_opportunity_notify.py`. The diff aligns the rejected-diagnostic test with the 30-item report cap and explicitly checks the 5 omitted diagnostics summary.
3. **Python validation workflow:** [Run 411 / 50823993015](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50823993015), job `validate` (156853606955), completed successfully. Every executed step succeeded; conditional failure steps were skipped.
4. **Regression test log:** the validation log reports 295 tests in 15.574s, followed by `OK`; application imports passed.
5. **Authenticated read-only checks:** the same validation job reports the Wallex and Nobitex read-only order-endpoint checks passed; public BTCUSDT REST smoke checks for both venues passed. No orders were submitted.
6. **Validation artifact:** run 411 uploaded non-expired `python-validation-report`, artifact ID 17447238028.
7. **Autonomous scanner workflow:** [Run 498 / 50823992867](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50823992867), job `read-only-scan` (156853598846), completed successfully on the same SHA. All 23 listed steps completed successfully, including state restore/save, offline regression, cross-exchange scan, durable-journal audit, fresh-process idempotency, rollback-only three-leg PostgreSQL fixture, separate single-exchange scan, and diagnostics upload.
8. **Cross-exchange REST/freshness/fail-closed audit:** the scan requested 293 markets, received 270 of 293 attempted books, rejected 33 invalid books, recorded 31 Wallex recovery failures, 2 stats divergences, and suppressed 1 stale Wallex candidate. Summary: 1 qualifying opportunity; 1 Paper attempt; 1 Paper execution; virtual inventory enabled. A Wallex bulk snapshot was accepted only with HTTP 200, explicit Cache MISS, bounded response-age metadata, and request cache bypass. No cache-hit or stale candidate was accepted.
9. **Separate single-exchange scans:** Wallex accepted 342 books and qualified 0 triangles; Nobitex accepted 574 books and qualified 0 triangles. Near-misses remained below the 2.25% net threshold. Both venue scans remained separate.
10. **Paper ledger and risk audit:** the scan recorded one synthetic-inventory cross-exchange Paper result (ONETMN, Wallex buy / Nobitex sell): gross 13,070.54 Toman, fees 1,782.68, slippage 1,426.14, transfer estimate 1,050.00, net 8,811.72 Toman. The durable audit reported 2 executions / 4 filled pair-legs and matching risk/ledger daily PnL of 17,623.44398340 Toman. This is simulated and not withdrawable. The audit reported `safe_to_submit=false`.
11. **Fresh-process idempotency:** `PAPER_IDEMPOTENCY_TEST_OK committed_pair=2 fresh_process_retry=duplicate risk_unchanged=true cleanup=scheduled`; cleanup also passed.
12. **Three-leg PostgreSQL atomicity fixture:** `TRIANGLE_PAPER_POSTGRES_INTEGRATION_OK three_filled_legs=true duplicate_replay=true rollback_verified=true`. This was a rollback-only synthetic fixture, not a live order.
13. **Telegram multipart recovery:** regression logs exercised failure after confirmed part 25/29 and after part 1/2; the next invocation resumed the pending report before sending the current scan. The current cross-exchange report was logged as sent successfully (qualifying=1). Ambiguous delivery of the interrupted chunk can still duplicate if Telegram accepted the request before the connection reset; this remains an inherent external-acknowledgement limitation.
14. **Opportunity report completeness:** the test suite includes `test_more_than_twenty_qualifying_opportunities_are_all_reported` (27 opportunities) and `test_large_rejected_diagnostics_are_capped_but_qualified_opportunities_remain_complete`; rejected diagnostics are bounded without truncating qualifying opportunities.

### Current-head result and remaining release gates

- Python validation and the full autonomous READ-ONLY/PAPER scanner both completed successfully on the same current head `c275ac6`.
- The autonomous run confirmed one cross-exchange Paper execution with virtual inventory only; both single-exchange scans found zero qualifying triangles.
- Freshness remains capped at 180 seconds. Cache HIT, unknown cache state, stale data, invalid books, and unavailable freshness evidence remain fail-closed.
- Daily-risk and durable-ledger checks passed in the current workflow; the PostgreSQL three-leg transaction test was rollback-only.
- No real order, cancellation, withdrawal, or transfer was submitted. Live trading remains disabled.
- Still outstanding: multiple consecutive successful scheduled runs on this head; proof that the intended deployment's durable store persists across independent runner executions (the workflow's triangle JSON state is also restored/saved through Actions cache); explicit external Telegram acknowledgement/reconciliation for ambiguous sends; WebSocket remains unavailable in prior evidence and REST remains the verified data path; final operator runbook and permission review.
- Therefore this evidence improves the handoff position but does not yet satisfy final delivery. Do not treat a successful CI run or a synthetic Paper result as production readiness or real profit.


## Technical review addendum — 2026-12-22 (Telegram state integrity)

This record is scoped to branch `fix/wallex-triangle-freshness-paper`. No change was made to `main`; no live order, cancellation, withdrawal, or transfer was attempted.

### Independently completed activities

1. Refreshed branch refs: working branch head was `272b0c07222b917eb42583b365711560a794ccf3`; `main` remained `7761e4081b9d8df52bd494520a47a12b2aa6ea65`.
2. Compared branch against main: branch was 355 commits ahead and 0 behind at that snapshot; after this review's two code/test commits it is 357 ahead and 0 behind.
3. Inspected latest evidence commit `272b0c0`; it only amended this checklist and its recorded evidence referred to prior scanner head `c275ac6`, not the new HEAD.
4. Inspected Python validation Run [50979805985](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50979805985), job `validate` (`157384917862`): completed successfully on `272b0c0`.
5. Audited that job's log: 295 unit tests passed; compileall, Telegram poller compile, app imports, Wallex read-only endpoint, Nobitex read-only endpoint, and both public BTCUSDT REST smoke checks passed.
6. Confirmed validation artifact `python-validation-report`, ID `17513933801`, non-expired.
7. Inspected full autonomous scanner Run [50823992867](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50823992867), job `read-only-scan` (`156853598846`): all listed steps completed successfully, but its head was `c275ac6`, one commit before `272b0c0`.
8. Downloaded and inspected scanner artifact `arbitrage-read-only-agent-50823992867`, ID `17446678251`: 295 tests passed; cross-exchange summary was 293 requested, 270 received, 33 invalid books, 31 Wallex recovery failures, 2 stats divergences, 1 stale Wallex candidate suppressed, 1 qualifying Paper attempt/execution with virtual inventory. Separate single-exchange log reported 342 Wallex books and 574 Nobitex books; no qualified triangle on either venue.
9. Audited freshness/cache behavior in `unpacked/live/exchanges.py`, `unpacked/tests/test_wallex_triangle_freshness.py`, and artifact logs: Cache HIT and unknown cache state are rejected; a stale Wallex activity sample at 67,011.5 seconds was suppressed; three-leg freshness tests reject >180 seconds and missing/non-finite timestamps. REST bulk attempt in this scanner was Cache HIT, so the scanner used individually verified Cache MISS fallback; 23 cached individual responses were rejected.
10. Audited the Telegram outbox loader in `unpacked/live/opportunity_notify.py`: corrupt JSON or a valid non-object state previously fell back to an empty state, risking silent loss of an interrupted multipart outbox and duplicate alert delivery.
11. **Code fix:** changed unreadable/corrupt/non-object Telegram state handling to fail closed; notification returns without sending and preserves the bad state for operator recovery. Commit `7977bee3cdd478bf7c57cac3611b7eed8967d228`.
12. **Regression coverage:** added tests for malformed JSON and non-object state, asserting no Telegram send and no overwrite. Commit `025aa0870b4deb1f20ff3edd8900db4bfb5806e7`.
13. Reviewed Paper three-leg and daily-risk implementation in `unpacked/live/triangle_paper.py` and `unpacked/live/risk.py`: the local Paper path serializes risk/ledger updates, checks projected daily loss before new legs, and reconciles all three filled legs; the durable PostgreSQL path is separately covered by rollback-only integration and idempotency tests in the previous scanner run.
14. Verified the two latest workflow runs created by the code commit: Python validation [51007204014](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51007204014) and public market scan [51007204023](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51007204023) were still in progress when this record was written, both on commit `7977bee3`. They are not counted as successful, and they do not include the subsequent regression-test commit `025aa08`.

### Release status

- The latest full autonomous scan evidence is on `c275ac6`, not current HEAD.
- The current HEAD `025aa08` contains the Telegram state fail-closed fix and two regression tests; these exact tests have not yet been confirmed by a completed CI run.
- Current scanner runs on `7977bee3` must be treated as in progress until GitHub reports a final conclusion.
- Operational gaps remain: consecutive scheduled runs on current HEAD, durable store persistence across independent runner executions, external Telegram acknowledgement/reconciliation for ambiguous sends, and the prior Wallex WebSocket 503 limitation.
- Freshness remains <=180 seconds; stale, Cache HIT, unknown cache state, and missing freshness evidence remain rejected. Cross-exchange and single-exchange reporting remain separate.
- All actions remain READ-ONLY/PAPER. Live trading remains disabled.


## Technical review addendum — 2026-12-22 (current HEAD b811133)

Scope: `Tttir01/Valex-nobitex-arb`, branch `fix/wallex-triangle-freshness-paper`. Main remains `7761e4081b9d8df52bd494520a47a12b2aa6ea65`; no merge, live order, cancellation, withdrawal, or transfer was performed.

### Ten independent activities completed

1. **Branch/base refresh and compare:** fetched both refs and compared `main...fix/wallex-triangle-freshness-paper`. Current branch HEAD is `b8111336360cc88b88fdebfe56ca38b9b1b60d72`; main is unchanged; branch is 359 commits ahead and 0 behind.
2. **Recent commit and failure-chain review:** inspected the latest commits and current Actions list. Runs 51007211317 and 51007370105 failed on the non-object Telegram-state regression (mock send unexpectedly called). The subsequent code correction is at current HEAD; no failed run was represented as a success.
3. **Autonomous workflow step audit:** Run [51007412557](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51007412557), job `read-only-scan` (157475181408), completed successfully on exact HEAD. Restore/save of triangle Paper state and Telegram multipart outbox, full regression, cross-exchange scan, durable journal audit, fresh-process idempotency, rollback-only three-leg PostgreSQL fixture, and separate single-exchange scan all completed successfully.
4. **Autonomous log/test audit:** job log reports 297 tests in 12.746 seconds, `OK`. Relevant tests include multipart failure recovery, cache-hit rejection, strict 180-second freshness, stale/missing timestamp rejection, concurrent idempotency, projected daily-loss rejection, and exactly-three-leg PostgreSQL transaction checks.
5. **Python validation/auth audit:** Run [51007412540](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51007412540), job `validate` (157474950698), completed successfully on the same HEAD. Wallex and Nobitex authenticated read-only order endpoints both PASS; public BTCUSDT REST smoke checks, compileall, poller compile, unit tests, and imports passed. No order was submitted.
6. **Artifact verification:** autonomous artifact `arbitrage-read-only-agent-51007412557`, ID `17524264708`, is present and not expired. Validation artifact `python-validation-report`, ID `17525487421`, is present and not expired.
7. **Telegram multipart/state integrity:** reviewed `unpacked/live/opportunity_notify.py`, `unpacked/tests/test_opportunity_notify.py`, and the failed/successful run logs. The non-object state test failed on earlier commits because a notification was sent despite invalid state; current HEAD fixes this and the full 297-test suite passes. Multipart checkpoint tests cover resume after early and late-part failure. Ambiguous Telegram acceptance remains non-idempotent externally; no exactly-once claim is made.
8. **REST quality, bulk/single, cache and freshness:** current cross-exchange log requested/received 293/293 books; Wallex bulk source was HTTP 200, explicit Cache MISS, request cache bypass, response age bounds 0.445–1.445s and 7.346s request elapsed. Market-stats accepted 338 and rejected 32; cycle summary recorded 33 invalid books (6 empty, 25 wide), 31 Wallex recovery failures, 2 stats divergences, and 1 stale Wallex candidate suppressed. Cache HIT recovery attempts were rejected. No stale/cache-hit candidate was accepted.
9. **Independent single-exchange and risk/ledger audit:** Wallex single-exchange scan accepted 338 books and qualified 0 triangles; Nobitex freshness diagnostic covered 574 books and its scan qualified 0 triangles. Cross-exchange summary: 0 qualifying opportunities, 519 candidates below the 2.25% minimum, 0 Paper attempts/executions. Paper DB audit reported executions=2, filled_legs=4, and matching risk/ledger PnL 17,623.44398340 Toman; fresh-process retry reported duplicate=true and risk_unchanged=true. Rollback-only PostgreSQL fixture reported three_filled_legs=true, duplicate_replay=true, rollback_verified=true. This fixture is not a real trade.
10. **Delivery-gate/documentation refresh:** this addendum records the exact current-head evidence and distinguishes completed CI from unresolved deployment gates. No production-readiness claim is made.

### Current-head result and unresolved gates

- Both autonomous scanner and Python validation completed successfully on exact HEAD `b811133`.
- No cross-exchange opportunity qualified in this scan; neither independent single-exchange scan found a qualifying triangle. No Paper execution was made in this run.
- Freshness remains capped at 180 seconds; stale, cache-hit, unknown-cache, invalid-book, and unavailable-freshness cases remain fail-closed.
- Three-leg PostgreSQL behavior passed a rollback-only integration fixture; the workflow also restores/saves local triangle JSON state via Actions cache. Persistence across independent intended production runners is not yet proven.
- Earlier Python validation runs on commits `025aa08` and `7094c46` failed because the non-object Telegram state regression exposed a real notification fail-open. The correction is included in `b811133`; both workflows now pass on this exact head.
- Wallex WebSocket remains a known operational limitation from the latest dedicated probe evidence (Socket.IO HTTP 503); REST is the currently verified path.
- External Telegram delivery acknowledgement/reconciliation for an ambiguous send, multiple consecutive scheduled runs on the same head, intended deployment DB persistence, and operator handoff/runbook review remain release gates.
- No percentage or time estimate is assigned. Do not enable live trading or merge to main as part of this review.

### Next ten concrete actions

1. Collect a second consecutive scheduled autonomous run on the same code head and compare diagnostics.
2. Collect a third consecutive run and check for stale/cache-hit leakage or unresolved state.
3. Compare Wallex bulk snapshot with individually recovered books for a controlled sample, preserving Cache MISS and 180-second rules.
4. Classify each Wallex invalid/recovery failure by reason and endpoint response; do not loosen acceptance thresholds.
5. Verify the intended deployment's PostgreSQL URL/required mode without printing credentials; confirm triangle journal actually routes to PostgreSQL rather than local JSON.
6. Run a two-independent-runner persistence test against an isolated PostgreSQL fixture and verify duplicate execution does not alter PnL.
7. Inspect daily-loss guard under concurrent triangle attempts and confirm no leg inserts occur after projected loss breach.
8. Test Telegram multipart recovery with a controlled bot/chat and an operator reconciliation record for ambiguous sends; never auto-retry ambiguous delivery.
9. Re-run the dedicated Wallex WebSocket probe and document whether the 503 persists; retain REST as fallback.
10. Complete operator runbook, rollback/recovery instructions, and final permission review; stop code changes only after every release gate has evidence.


## Automation verification — 2026-12-23 (current branch head 15e2c4b)

Scope: Wallex and Nobitex only; READ-ONLY/PAPER. No real order, cancellation, withdrawal, transfer, live enablement, merge, or main-branch update.

### Ref and commit evidence
- Branch head: 15e2c4b8b0b99e336d00626ec3cfe87f15bd0223, commit message "Record current-head validation and scanner evidence" (2026-12-22).
- Main: 7761e4081b9d8df52bd494520a47a12b2aa6ea65, unchanged.
- Compare main...branch: 360 commits ahead, 0 behind.
- The current HEAD commit changes only this checklist (+42 lines); scanner implementation is unchanged from parent b8111336360cc88b88fdebfe56ca38b9b1b60d72.

### Ten independent technical activities
1. Ref integrity: fetched branch and main refs; verified exact SHAs and unchanged main.
2. History/diff review: compared main to branch and inspected current HEAD patch; only DELIVERY_CHECKLIST.md changed.
3. Latest Actions inventory: enumerated the newest 12 branch runs; distinguished completed, failed, cancelled and successful results. No in-progress run was treated as successful.
4. Current-head Python job audit: Run 51043148830 (#418), job 157596130239, completed success; 8 substantive steps succeeded, conditional failure steps were skipped.
5. Python regression log audit: 297 tests passed in 11.085 seconds; application imports passed.
6. Authenticated REST audit: Wallex and Nobitex read-only authentication checks both PASS; no order submitted. Public BTCUSDT smoke tests were part of this validation workflow.
7. Artifact audit: Run 51043148830 uploaded non-expired python-validation-report artifact 17540836307 (272 bytes).
8. Latest autonomous scanner audit: Run 51007412557 (#504) on parent code SHA b811133 completed success; its read-only-scan job 157475181408 completed all 23 steps successfully.
9. Scanner regression and safety log audit: 297 tests passed in 12.746 seconds; logs explicitly show stale/missing timestamps rejected, Cache HIT restore-key used only for workflow state (not market data), and the market scan produced 0 qualifying cross-exchange opportunities, 0 Paper attempts, 0 Paper executions. It received 293/293 books; 33 invalid, including 6 empty, 25 wide; 31 Wallex recoveries failed, 2 stats divergences, and 1 stale Wallex candidate was suppressed. 519 candidates were below minimum.
10. Independent single-exchange and durable Paper audit: Wallex accepted 338 books / 0 qualifying triangles; Nobitex accepted 574 / 0 qualifying triangles. PostgreSQL audit reported 2 prior executions and 4 filled legs with matching risk/ledger PnL 17,623.44398340 Toman. Fresh-process retry was duplicate=true and risk_unchanged=true; rollback-only three-leg fixture passed.
11. Telegram regression audit: current tests cover corrupt/non-object state fail-closed, multipart chunk resume, all qualifying opportunities beyond 20, and rate limiting. Actual external exactly-once acknowledgement remains unavailable; ambiguous send cannot be safely auto-retried.
12. Workflow configuration audit: autonomous workflow sets PAPER_MODE=true and ENABLE_LIVE_TRADING=false, requires durable DB for Paper, and keeps cross-exchange and single-exchange scans separate. The separate public-market scan workflow is public-scan-only and is not evidence of authenticated Paper persistence.
13. Paper store/schema audit: triangle journal uses one PostgreSQL transaction and shared advisory risk lock; schema constrains exchange to Wallex/Nobitex and leg index to 1..3. Unit and rollback-only integration tests cover three filled legs, idempotent replay, incomplete execution quarantine, daily-loss rejection and rollback.
14. Delivery gate update: this addendum records current evidence and leaves production deployment, consecutive scheduled-run durability and Telegram acknowledgement as open gates.

### Current evidence and open gates
- Python validation is green on exact current HEAD 15e2c4b.
- Latest full autonomous scanner is green on parent code SHA b811133; current HEAD differs only in this checklist. The autonomous workflow has not been rerun on the exact documentation-only HEAD.
- Cross-exchange and both single-exchange scans found no qualifying opportunity in Run 504. No Paper execution was made in that scan.
- Run 504's durable audit and isolated tests passed, but this does not prove durable state across separate production runner environments; the workflow still uses Actions cache restore/save for local triangle state.
- The prior unresolved Telegram ambiguous-acceptance limitation remains.
- The dedicated Wallex WebSocket 503 limitation remains from prior probe evidence; REST is the verified path.
- Freshness remains <=180 seconds; stale, missing timestamp, unknown cache status and Cache HIT remain rejected. No threshold was relaxed.
- Main remains unchanged. No merge or live exchange mutation was performed.


## Automation verification — 2026-12-23 (fresh run, HEAD 10ba24f)

Scope remains Wallex + Nobitex only; READ-ONLY/PAPER. No live orders, cancellations, transfers, withdrawals, live enablement, merge, or main-branch mutation.

### Fresh ref and CI evidence
- Branch HEAD: 10ba24f4c58ddcb5166c854f36137779ed40dd8d; main HEAD: 7761e4081b9d8df52bd494520a47a12b2aa6ea65.
- Direct compare main...branch: 361 commits ahead, 0 behind. Compare from previous documented scanner code b811133 to current HEAD shows exactly two commits, both touching only this checklist; scanner code has not changed since b811133.
- Latest Python validation: Run 51254449943 on exact HEAD 10ba24f4c58ddcb5166c854f36137779ed40dd8d; completed success. Job 158321374717 completed all substantive steps: secret-presence check (values not printed), dependencies, authenticated read-only endpoints, compile/tests/imports/public API smoke tests, artifact upload.
- Validation log: 297 tests passed in 14.089 seconds; imports OK; Wallex BTCUSDT PASS; Nobitex BTCUSDT PASS. WALLEX fallback regression explicitly discarded Cache HIT and rejected the individual fallback when its response was cached. Unknown cache state and unavailable timestamps remain fail-closed.
- Artifact 17629427548 (python-validation-report, 272 bytes) exists and is not expired.

### Latest full scanner evidence (not on current HEAD)
- Latest available autonomous full scan remains Run 51007412557 on code SHA b811133, dated 2026-12-22; it completed all 23 job steps successfully. No full autonomous scan has been run on exact current HEAD 10ba24f4c58ddcb5166c854f36137779ed40dd8d; do not treat the older scan as current-head operational validation.
- Its REST bulk Wallex response was HTTP 200, Cache MISS, request-cache-bypass true, 338 books accepted after 32 market-stats rejections. The response header Date delta was 0.445 seconds and the conservative response-age bound was 0.445..1.445 seconds; freshness gate remained <=180 seconds.
- Single-exchange result: Wallex 338 accepted books / 0 qualified triangles; Nobitex 574 accepted / 0 qualified triangles. No stale candidates passed.
- PostgreSQL integration log: three filled legs true, duplicate replay true, rollback verified true. Fresh-process retry reported duplicate=true and risk_unchanged=true. This is test/audit evidence, not proof of continuous production deployment.

### Paper and workflow safety audit
- unpacked/live/triangle_paper.py checks TRIANGLE_PAPER_DB_REQUIRED; current .github/workflows/arbitrage-autonomous-agent.yml single-exchange job explicitly sets it to true. PostgreSQL path rejects non-PAPER/live-enabled configuration and requires exactly three normalized legs.
- unpacked/live/triangle_paper_store_postgres.py uses one transaction, a shared advisory risk lock, locks daily risk state, checks three pre-existing filled legs for duplicate replay, enforces current/projected daily loss, inserts all three filled legs and updates risk state atomically.
- Workflow still restores/saves local JSON files using Actions cache for non-DB triangle/Paper state and Telegram outbox. Cache restore/save is workflow state transport, not a durable transactional database guarantee. The PostgreSQL journal is the durable source for the three-leg triangle store; persistence of all other runner state across arbitrary runners remains a deployment gate.
- Telegram tests cover corrupt/non-object state fail-closed, all qualifying opportunities, multipart resume, and late-part resume. Telegram Bot API still cannot provide exactly-once acknowledgement for ambiguous network outcomes.
- WebSocket probe remains a separate open gate; REST is the validated fallback. Do not infer WebSocket health from REST success.

### Remaining release gates
1. Run the complete autonomous scanner on exact HEAD 10ba24f4c58ddcb5166c854f36137779ed40dd8d; current evidence is Python validation on HEAD plus full scanner on parent code.
2. Demonstrate consecutive scheduled runs with DB state continuity and no reliance on ephemeral runner-local files for critical state.
3. Reconcile ambiguous Telegram sends operationally; do not blindly retry an outcome that may already have been accepted.
4. Repeat the dedicated Wallex WebSocket probe; retain REST fallback and do not weaken the 180-second freshness rule.
5. Preserve the explicit live-trading lock and require all release gates before declaring delivery.

## Operational review record — 2026-12-23 (current-head audit)

Scope: READ-ONLY/PAPER only; no live orders, cancellations, transfers, main-branch writes, or merges.

### Current branch and workflow evidence

- Branch `fix/wallex-triangle-freshness-paper`: `a5708d4f8de3bc8102ed3581fae91091b450d946`.
- Main: `7761e4081b9d8df52bd494520a47a12b2aa6ea65`; compare reports 363 ahead, 0 behind.
- Autonomous scanner run [51285181052](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51285181052): completed/success on the current branch head. Job `read-only-scan` completed; all listed steps passed, including full offline tests, cross-exchange scan, durable journal audit, fresh-process retry idempotency, rollback-only three-leg PostgreSQL fixture, and separate single-exchange scan.
- Python validation run [51285181079](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51285181079): completed/success on the same head. Job `validate` completed; authenticated read-only order endpoint checks, compile/tests/imports and public REST smoke checks passed.
- Offline suite: 300 tests passed in 8.074s. Wallex BTCUSDT and Nobitex BTCUSDT REST smoke checks passed.
- Artifacts: scanner `arbitrage-read-only-agent-51285181052` (ID 17642293901, 55,930 bytes); validation `python-validation-report` (ID 17641079388, 272 bytes); both unexpired at review time.

### Current-head market observations

- Cross-exchange cycle: 293 requested/received orderbooks; 0 qualifying opportunities; 30 invalid books; Wallex 5 empty and 23 wide; 28 Wallex recovery failures; 2 stats divergences; 526 below-minimum-profit candidates; 0 paper attempts/executions.
- Wallex single-exchange: eligible bulk snapshot HTTP 200, explicit Cache MISS, request cache bypass enabled; 341 books; HTTP Date delta 0.362s and conservative response-age bounds 0.362–1.362s; 0 qualifying triangles.
- Nobitex single-exchange: 574 accepted books; sample book timestamps were fresh; 0 qualifying triangles.
- No stale opportunity was accepted in this run. Unit tests explicitly reject Cache HIT, unknown cache state, unavailable timestamps and triangle legs older than 180 seconds.
- Example near misses were negative after modeled fees/slippage; no threshold was relaxed.

### Persistence and safety audit

- Cross-exchange paper store `unpacked/live/paper_store_postgres.py` validates the two distinct Wallex/Nobitex venues, serializes shared Toman risk with a PostgreSQL advisory transaction lock, and quarantines incomplete existing pairs.
- Single-exchange triangle store `unpacked/live/triangle_paper_store_postgres.py` requires exactly three legs and stores the three rows plus shared risk update transactionally. Workflow sets `TRIANGLE_PAPER_DB_REQUIRED=true`; missing database configuration fails closed.
- SQL migration `unpacked/sql/002_triangle_paper_journal.sql` creates the three-leg journal with constraints and RLS; table access is revoked from public/anon/authenticated and granted to service_role.
- Unit and rollback-only integration checks passed. This proves the configured CI database path and rollback fixture, not a separately deployed long-running production service.
- Telegram tests include multipart resume, invalid/corrupt state fail-closed, and complete qualifying-opportunity reporting; the suite passed. Ambiguous send acknowledgement can still duplicate one chunk because Telegram sendMessage has no idempotency key.
- The workflow still restores/saves JSON state through Actions cache for selected local state paths. That cache is not the durable database; durable paper journal is separate and required by the DB-required flags.

### Remaining release gates

- Demonstrate multiple consecutive scheduled runs on the same current code with cross-run durable journal state and no unresolved executions.
- Inspect actual PostgreSQL audit output for current-run row counts and verify no partial/unknown three-leg execution remains.
- Continue diagnosing 28 Wallex recovery failures and invalid/empty/wide books; do not weaken the 180-second freshness or cache fail-closed rules.
- Obtain an operational Telegram delivery acknowledgement or operator reconciliation for ambiguous sends.
- Keep WebSocket as unavailable unless a new probe explicitly passes; current REST success is not WebSocket evidence.
- Final handoff remains blocked until all above gates and runtime permission review pass.


## Current-head Python validation — 2026-12-23 (verified 2026-12-24)

- Branch head validated: `10ba24f4c58ddcb5166c854f36137779ed40dd8d`.
- [x] Python validation Run 51254449943 completed `success` on this exact branch SHA.
- [x] Job `validate` (158321374717) completed; all substantive steps succeeded.
- [x] Regression log: 297 tests passed in 14.089s; application imports passed.
- [x] Authenticated READ-ONLY checks: Wallex PASS; Nobitex PASS. No order was submitted.
- [x] Public REST smoke checks: Wallex BTCUSDT PASS; Nobitex BTCUSDT PASS.
- [x] Non-expired artifact `python-validation-report`, ID 17629427548, uploaded.
- [ ] This is Python validation only; it is not a full autonomous scanner run. A scheduled workflow lookup for this exact SHA returned no run.
- [ ] The full current-head operational scan, consecutive-run persistence, deployed PostgreSQL recovery, and Telegram ambiguous-send reconciliation remain release gates.
- Node.js 20 deprecation warning was emitted by the runner; it did not fail the job.
- No live exchange mutation, merge, or main-branch update was performed.


## 2026-12-24 follow-up — Telegram outbox and validation gate

- Telegram multipart outbox validation now rejects an empty chunk list and blank chunk values. An empty outbox must not be treated as a delivered report or advance alert cooldown keys.
- Regression test: `test_empty_multipart_outbox_fails_closed_and_preserves_alert_keys` in `tests/test_opportunity_notify.py`. The test commit is newer than validation run `51540044019`; that run therefore does not include this test.
- Validation run `51540044019` completed with failure: 300 tests were discovered and one PostgreSQL integration test errored during cleanup with a foreign-key violation on `private.exchange_order_events`. The failure is in `test_postgres_order_store_integration.py:65`; do not treat the job as green.
- The same run's authenticated read-only checks passed for Wallex and Nobitex, and its public BTCUSDT API smoke checks passed for both venues. No order submission was performed.
- Full autonomous scanner run `51540044013` on commit `574da3c` remained in progress at the last check; no operational result is inferred from a running job.
- Next diagnostic: inspect the deployed PostgreSQL foreign-key definition and test cleanup behavior read-only. Do not alter production constraints or delete non-test records as part of diagnosis.


## 2026-12-24 scheduled engineering audit — branch HEAD 8a25901

Scope: `Tttir01/Valex-nobitex-arb`, branch `fix/wallex-triangle-freshness-paper` only. No main update, merge, live order, cancellation, or transfer was performed.

### Ten independently evidenced activities

1. Refreshed both branch refs. Branch HEAD was `8a25901ae17b00913bd180b82c3781221ee71558`; main remained `7761e4081b9d8df52bd494520a47a12b2aa6ea65`.
2. Compared branch to main: 368 commits ahead, 0 behind. Compare base is main; no merge performed.
3. Compared scanner SHA `2c2ddad4bcf8d1222bf944e3b4171c70f1ab47d5` with HEAD: the only difference is this checklist file (10 added lines before this addendum). Thus scanner code tree is identical, but no claim is made that the scanner workflow ran on the documentation-only HEAD SHA.
4. Audited exact-HEAD Python Validation Run [51540236108](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51540236108), job `validate` 159287134979: all substantive steps succeeded; 301 tests passed in 7.569s, imports passed, authenticated READ-ONLY Wallex and Nobitex checks passed. No order was submitted.
5. Audited scanner Run [51540049109](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51540049109), job `read-only-scan` 159287200269: all 23 steps succeeded, including restore/save, regression, cross-exchange scan, journal audit, fresh-process idempotency, rollback-only three-leg PostgreSQL fixture, and separate single-exchange scan. It ran on `2c2ddad`, whose code tree matches HEAD; the only intervening change was documentation.
6. Read scanner logs: 301 tests passed in 7.377s. Cross-exchange summary: 293/293 books received; 38 invalid (5 empty, 33 wide); 38 Wallex recovery failures; 510 below-minimum candidates; 0 qualifying opportunities; 0 Paper attempts/executions. Do not interpret a green workflow as a profitable market result.
7. Audited live REST/freshness: Wallex bulk was HTTP 200, explicit Cache MISS, request cache bypass, 340 usable market-stat books, response-age bounds 0.248–1.248s. The response itself did not provide an exchange timestamp. Cache HIT fallback is explicitly rejected in regression logs. Nobitex bulk accepted 574 books. Separate triangle scans: Wallex 340 accepted / 0 qualified; Nobitex 574 accepted / 0 qualified. The <=180s freshness rule remains unchanged.
8. Audited durable journal recovery and risk gate: log reports `backend=postgresql checked=2 unresolved=2 integrity_ok=true safe_to_submit=false`; the application explicitly says no automatic retry and manual reconciliation is required. Paper attempts remained zero. This is a hard safety block, not a successful recovery.
9. Audited Paper journal and Telegram: `PAPER_DB_AUDIT_OK executions=2 filled_legs=4` with matching risk/ledger PnL 17,623.44398340 Toman; fresh-process retry returned duplicate=true and risk_unchanged=true; rollback-only three-leg fixture reported three_filled_legs=true, duplicate_replay=true, rollback_verified=true. Telegram tests include empty/corrupt state fail-closed, multipart resume/rate limiting, and all 27 qualifying opportunities visible in a synthetic test. External ambiguous-send acknowledgement remains unavailable.
10. Investigated older failed validation Run [51540044019](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51540044019): 300 tests discovered; one PostgreSQL order-journal integration test errored during cleanup with FK violation on `exchange_order_events_exchange_client_order_id_fkey`. The fixture deletes event rows before parent order rows, but the referenced production schema/constraint definition was not available at the checked paths. No speculative SQL or production mutation was made. Later validation on current HEAD passed; the cleanup issue remains a test-fixture reliability item to resolve against the actual migration/schema.

### Artifacts and current-head evidence

- Scanner artifact: `arbitrage-read-only-agent-51540049109`, ID 17749101601, non-expired.
- Exact-HEAD validation artifact: `python-validation-report`, ID 17749775026, non-expired.
- Exact-HEAD Python validation is green. Full scanner evidence is from the immediately preceding code-identical SHA `2c2ddad`, not the documentation-only HEAD itself.

### Release gates still open

- Resolve and manually reconcile the two persistent unresolved order-journal records; keep `safe_to_submit=false` until independently verified.
- Fix the PostgreSQL integration cleanup FK failure only after inspecting the deployed migration/constraint and ensuring test-owned rows are deleted in dependency order.
- Obtain repeated scheduled scanner runs with the same code and verified durable DB state across independent runners.
- Obtain operator-visible Telegram acknowledgement/reconciliation for ambiguous sends.
- WebSocket availability remains unproven; REST is the currently verified path.
- Continue diagnosing invalid/wide/empty Wallex books and recovery failures without weakening Cache MISS, fail-closed, or 180-second freshness.

No live trading, order submission, cancellation, transfer, main update, or merge occurred.


## 2026-12-25 scheduled audit — current HEAD a875d85c049bf373b52e55685731e221fdb4f83f

Scope: Wallex and Nobitex only; READ-ONLY/PAPER. No main update, merge, order submission, cancellation, or transfer.

### Fresh evidence
- Branch HEAD: `a875d85c049bf373b52e55685731e221fdb4f83f`; main: `7761e4081b9d8df52bd494520a47a12b2aa6ea65`; compare: 369 ahead, 0 behind.
- Python validation Run [51574566445](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51574566445) ran on exact HEAD and completed success. Job `validate` (159401260014): substantive steps succeeded; 301 tests passed in 13.951s; imports and public REST smoke checks for Wallex/Nobitex passed. Artifact `python-validation-report` ID 17763072462 is not expired.
- Autonomous scanner Run [51540049109](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51540049109) ran on `2c2ddad`. Compare from that SHA to current HEAD shows exactly two commits and only `unpacked/DELIVERY_CHECKLIST.md` changed; scanner code is unchanged. All 23 substantive scanner steps succeeded.
- Cross-exchange: 293/293 books received; 38 invalid (5 empty, 33 wide); 38 Wallex recovery failures; 510 below-minimum candidates; 0 qualifying opportunities; 0 Paper attempts/executions. Telegram scan report sent.
- Separate triangle scans: Wallex 340 accepted / 0 qualified; Nobitex 574 accepted / 0 qualified. Wallex bulk was HTTP 200, explicit Cache MISS and request cache bypass; response-age bounds 0.248–1.248s. Exchange event timestamp was not provided, so response age is not represented as exchange-event freshness. The <=180s rule and fail-closed timestamp tests remain mandatory.
- Durable order journal recovery reported `backend=postgresql checked=2 unresolved=2 integrity_ok=true safe_to_submit=false`. This is a release blocker. The separate exchange open-order API check reported no unresolved exchange open orders; it does not clear the two persistent journal records.
- Paper audit reconciled 2 executions / 4 filled pair legs and PnL 17,623.44398340 Toman. Fresh-process pair replay was duplicate=true with risk unchanged; rollback-only three-leg PostgreSQL fixture passed. These do not authorize execution while the durable order journal remains unresolved.
- Historical validation Run [51540044019](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51540044019) failed 1 of 300 tests during PostgreSQL order-journal integration cleanup with FK violation on `exchange_order_events_exchange_client_order_id_fkey`. The test already deletes matching event rows before parent order rows. Checked migration `001_exchange_order_journal.sql` defines a differently named FK with ON DELETE CASCADE; deployed schema/constraint may differ. Do not change cleanup SQL or production schema until the actual deployed constraint and test-owned rows are inspected. A later scanner run passed this test, but the earlier cleanup anomaly remains open.
- Telegram multipart checkpoint tests pass, but ambiguous network delivery can still duplicate the unconfirmed chunk; no external acknowledgement/reconciliation evidence is available.

### Release gate
- Keep `safe_to_submit=false`; do not clear, retry, delete, or mutate the two unresolved journal records automatically.
- Manual read-only inspection/reconciliation of those records is required. Direct DB inspection was not attempted in this audit because the connected Supabase context exposes two accounts and the intended project/account mapping is not unambiguous; do not guess an account or project.
- No full autonomous scanner run exists on exact HEAD; the latest scanner evidence is code-identical except for this checklist. Obtain an exact-head scheduled run and repeated consecutive runs.
- Resolve the PostgreSQL cleanup/schema discrepancy only after read-only inspection of the deployed FK definition.

No live order, cancellation, transfer, main update, or merge occurred.


## 2026-12-25 follow-up — Telegram outbox metadata integrity

- Validation on commit 8a25901 completed successfully: run 51540236108, job 159287134979; 301 tests passed, imports and public BTCUSDT smoke checks passed, authenticated read-only checks for Wallex and Nobitex passed.
- Review of the multipart outbox found that malformed `sent_at` or `alert_keys` metadata could be accepted after message delivery, allowing the outbox to be deleted without recording valid cooldown keys. This could cause repeated alert delivery after a malformed persisted state.
- Updated `live/opportunity_notify.py` to validate checkpoint type, nonnegative integer `sent_at`, a list of non-empty unique alert keys, and to preserve the pending outbox when metadata is invalid.
- Added `tests/test_telegram_outbox_metadata.py` with regression cases for missing timestamp, non-list alert keys, and duplicate alert keys. These tests are newly committed and are NOT covered by run 51540236108.
- Current branch HEAD after code and test commits: `2538c6fc4956efefa9eedec2db70317f1c1e7283`. No push-triggered workflow run was returned for this exact SHA at the time of this check; do not infer test success.
- Workflow audit: autonomous scanner has separate cross-exchange and single-exchange steps, sets `ENABLE_LIVE_TRADING=false`, and requires durable PostgreSQL for both PAPER paths. It also restores/saves JSON state through GitHub Actions cache; cache is not a substitute for the durable PostgreSQL ledger.
- Remaining release gate: run Python validation and the complete autonomous scanner on the exact current HEAD, then verify consecutive-run state restoration and live REST freshness. No main-branch change, merge, exchange order, cancellation, or transfer was performed.


## 2026-12-26 exact-head verification — Telegram outbox and persistent-journal gate

Reviewed branch head `78d46db5a38e63b9f6ec92f75f08db458ae9e195` on 2026-12-26. The branch compare against main reports 375 commits ahead and 0 behind; main remains `7761e4081b9d8df52bd494520a47a12b2aa6ea65`.

### Exact-head Actions evidence

- Python validation Run [51772874049](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51772874049), run number 442, completed success on exact HEAD. Job `validate` completed success; setup, checkout, Python, secret-presence check (values not printed), dependencies, authenticated read-only order-endpoint checks, compile/tests/imports/public REST smoke, and artifact upload passed. Two conditional failure gates were skipped because their failure conditions were false.
- Autonomous READ-ONLY scanner Run [51772874151](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51772874151), run number 533, completed success on the same exact HEAD. Job `read-only-scan` completed success; all 23 operational steps passed, including full offline regression, cross-exchange scan, persistent paper audit, fresh-process idempotency, rollback-only three-leg PostgreSQL fixture, and separate single-exchange scan.
- Scanner artifact `arbitrage-read-only-agent-51772874151`, ID 17843222709, was downloaded and inspected. It contains agent tests/scan logs, separate single-exchange log, risk state, Telegram state, triangle paper order state, and triangle paper risk state.
- Regression log: 307 tests passed in 6.606 seconds; imports passed. Telegram metadata tests reject string, float, and boolean `next_part` values before any send, preserving the pending outbox. No real order action is involved.

### Exact-head market and safety results

- Cross-exchange: 293 markets requested; 293 books received; 37 invalid books (5 empty Wallex, 32 wide Wallex); 37 Wallex recovery failures; 512 candidates below minimum net profit; 0 qualifying opportunities; 0 paper attempts and 0 paper executions. Stale Wallex/Nobitex counts were 0 in this scan.
- Separate single-exchange scan: Wallex 340 accepted books / 0 qualified; Nobitex 574 accepted books / 0 qualified.
- Wallex bulk source log: HTTP 200, explicit Cache MISS, cache bypass enabled, response-age bounds 0.243..1.243 seconds, request elapsed 4.752 seconds; exchange event timestamp was not provided. Missing event timestamps must not be inferred from HTTP response age; triangle freshness remains fail-closed and <=180 seconds.
- Telegram scan report sent successfully with qualifying=0. Single-exchange heartbeat was sent. No opportunity alert was generated.
- Persistent order journal recovery still reports `backend=postgresql checked=2 unresolved=2 integrity_ok=true safe_to_submit=false`. The separate exchange open-order read-only check reports no unresolved exchange open orders; that does not reconcile the two internal journal records. This remains a hard release blocker; no automatic retry, deletion, mutation, or submission is allowed.
- Paper audit: 2 pair executions / 4 filled pair legs; risk and ledger PnL both 17,623.44398340 Toman. Fresh-process replay was idempotent. The rollback-only three-leg PostgreSQL fixture passed. Triangle-specific persisted orders artifact was empty; do not confuse pair-paper rows with triangle-paper executions.
- Telegram outbox metadata validation is stricter: checkpoint must be an actual integer (not bool/string/float), sent_at a nonnegative integer, alert keys a list of unique nonblank strings. Malformed pending metadata fails closed before sending or deleting the outbox. Ambiguous network acceptance can still duplicate the unconfirmed chunk because Telegram sendMessage has no idempotency key.

### Release decision

- Exact-head Python validation and autonomous scanner both passed on 2026-12-25.
- Do not mark the system ready for paper submission while the persistent exchange-order journal has 2 unresolved records and `safe_to_submit=false`.
- Resolve those records only by authorized, read-only inspection of the correct database/project and reconciliation against Wallex/Nobitex evidence. Do not guess the connected Supabase account or alter records.
- Main was not changed; no merge, real order, cancellation, withdrawal, transfer, or live-mode activation occurred.


## 2026-12-26 read-only Supabase reconciliation — unresolved exchange-order journal

The connected Supabase accounts were enumerated read-only. The only active project whose name and private schema matched this repository's Arbix order-journal tables was the project named `Arbix` (status `ACTIVE_HEALTHY`). No database writes, migrations, deletes, or order actions were performed.

### Confirmed database facts

- `private.exchange_orders` contains two visible quarantined records, one for each supported venue. Both are `BTCUSDT` buy intents with `decision=quarantine` and `last_reason=status_lookup_failed:AccountAPIError`.
- Nobitex record: exchange order ID is present; expected quantity 2, filled quantity 0.5, remaining quantity 1.5. Its status is unresolved; do not infer whether the remainder is still open, canceled, or otherwise completed.
- Wallex record: exchange order ID is absent; expected quantity 2, filled quantity 0, remaining quantity 2. Its status is unresolved.
- Event aggregation shows 12 `status_lookup_failed:AccountAPIError` events for Nobitex, 12 for Wallex, and one additional Wallex `status_lookup_failed:TimeoutError`. All report `retry_allowed=false`.
- The scanner's independent open-order list check returned no unresolved open orders, but this does not reconcile the known Nobitex partial-fill record or the Wallex intent without an exchange order ID. Keep the startup gate closed.
- `private.paper_triangle_legs` has 0 rows in the schema inventory. The scanner artifact's triangle-paper-orders file is also empty. Pair-paper audit results are a separate journal and must not be counted as triangle executions.

### Confirmed deployed schema discrepancy

- The deployed FK is named `exchange_order_events_exchange_client_order_id_fkey`, validated, and its `confdeltype` is `a` (NO ACTION).
- Repository file `unpacked/sql/001_exchange_order_journal.sql` defines a differently named FK `fk_exchange_order_events_order` with `ON DELETE CASCADE`.
- The applied Supabase migration history contains `create_private_exchange_order_journal`; the live catalog does not match the repository migration's FK name/delete action. This confirms schema drift or an earlier table definition; it is not safe to repair by deleting or rewriting existing order/event rows.
- The earlier integration cleanup test deletes child events before parent orders. The historical FK failure still requires isolated reproduction against a disposable schema; do not weaken the production FK or alter production rows as a shortcut.

### Required reconciliation before release

- Keep `safe_to_submit=false`. Do not retry, cancel, delete, overwrite, or mark either quarantined record filled/canceled.
- The next permitted investigation is a read-only authenticated lookup of the exact Nobitex order ID and a separate Wallex reconciliation using the available intent metadata, with account/API errors captured without exposing credentials. If those lookups remain unavailable, operator-side exchange statements/support evidence are required.
- Only after both records are reconciled can an explicitly reviewed, forward-only schema migration be considered. No migration or DDL was applied in this review.


## 2026-12-26 root-cause correction — production database was used by an integration test

A read-only comparison of the two quarantined rows against `unpacked/tests/test_postgres_order_store_integration.py` identifies them as test fixtures, not evidence of real exchange submissions:

- The test creates client IDs as `w-<20 hex>` for Wallex and `n-<20 hex>` for Nobitex, with BTCUSDT buy quantity 2 and limit price 50,000.
- The deployed rows match those exact venue-specific client-ID patterns. The Nobitex exchange-order ID has the literal `test-` prefix and its stored fixture snapshot is exactly 0.5 filled / 1.5 remaining. The Wallex fixture is explicitly marked lookup-failed with no exchange-order ID.
- Each fixture has 15 journal events. The test code itself calls `register_intent`, `begin_submission`, `record_snapshot`, and `mark_lookup_failed`; its docstring says it never calls exchange APIs or submits an order.
- The Python validation workflow previously passed the operational `SUPABASE_DB_URL` into the full unit-test process. Thus the optional integration test wrote synthetic fixture rows into the same durable journal used by the scanner. The scanner subsequently retried read-only status lookups for those synthetic IDs and added repeated `status_lookup_failed` events. This explains the two persistent unresolved records and the `safe_to_submit=false` gate.
- The historical FK cleanup failure is consistent with a cleanup/concurrency race against the scanner on the same database, but that precise race has not yet been reproduced. The deployed FK remains NO ACTION while the checked-in SQL declares ON DELETE CASCADE.

### Corrective code change

- `unpacked/tests/test_postgres_order_store_integration.py` now requires `SUPABASE_TEST_DB_URL` and passes it explicitly to `PostgresExchangeOrderStore(dsn=...)`. It no longer reads `SUPABASE_DB_URL`.
- `.github/workflows/test-python.yml` now supplies only the dedicated `SUPABASE_TEST_DB_URL` secret to the test step, not the operational database URL.
- `unpacked/tests/test_workflow_safety_contract.py` adds a regression assertion that the integration test and workflow cannot fall back to the operational database variable.
- Validation Run [51898059730](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51898059730) completed success on commit `11d0d4ddbd06454df83ba9181d373e8b473f9a82`. It ran 308 tests successfully with 1 skipped; the new dedicated-test-database safety contract passed. The optional PostgreSQL integration test was skipped because no dedicated test database URL was configured. Compile, imports, authenticated read-only checks, and public REST smoke checks passed. Artifact: python-validation-report, ID 17892865990; report says RESULT=PASS.
- No production database rows were deleted or modified. The two confirmed fixture rows remain quarantined, so `safe_to_submit=false` remains in force until a separately reviewed cleanup is performed. Do not auto-delete them or relax the startup gate.
- The latest autonomous scanner run for the corrected code head was still pending at the time of this update; do not infer a scanner result from the successful Python validation.

### Remaining database actions

1. Keep the operational journal untouched and keep paper submission blocked.
2. Provision a dedicated test database and set only `SUPABASE_TEST_DB_URL` for integration testing; do not point it at the operational Arbix database.
3. Reproduce cleanup under the deployed NO ACTION FK in an isolated test database, including concurrent scanner activity, then add a deterministic regression.
4. Prepare a separately reviewed, transaction-scoped cleanup of only the confirmed synthetic fixture rows. No cleanup has been executed.


## 2026-12-26 scheduled verification — dedicated integration database guard

### Repository and branch evidence
- Repository: `Tttir01/Valex-nobitex-arb`.
- Work branch: `fix/wallex-triangle-freshness-paper`; default/main SHA remains `7761e4081b9d8df52bd494520a47a12b2aa6ea65`.
- GitHub compare reports the work branch ahead of main by 381 commits and 0 behind. No merge or main update was performed in this run.
- The last independently verified safety-fix commit is `11d0d4ddbd06454df83ba9181d373e8b473f9a82` (`Guard against production database use in integration tests`). It is 5 commits after the previously reviewed Telegram checkpoint-test commit `78d46db5a38e63b9f6ec92f75f08db458ae9e195`; the current branch compare contains one additional commit beyond that safety-fix commit, so do not label `11d0d4d` as the branch HEAD without resolving the ref SHA.
 
### CI evidence
- Python validation Run [51898059730](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51898059730): success; Job `160454771515`; 308 tests passed with 1 skipped; compile/import and authenticated read-only checks passed; public REST smoke checks for Wallex and Nobitex passed. Artifact `python-validation-report`, ID `17892865990`.
- The skipped test is the optional live PostgreSQL order-journal integration test. It skipped because `SUPABASE_TEST_DB_URL` was not configured. This is intentional: it must not write test fixtures to operational `SUPABASE_DB_URL`.
- Autonomous READ-ONLY scan Run [51898059739](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51898059739): success; Job `160455443003`; artifact `arbitrage-read-only-agent-51898059739`, ID `17893165154`.
- Scanner log: 293 markets requested/received; 41 invalid orderbooks; 6 empty Wallex books; 35 wide Wallex books; 41 Wallex recovery failures; 503 opportunities below minimum profit; 1 stale Wallex candidate suppressed; 0 qualifying cross-exchange opportunities; 0 Paper attempts/executions.
- Single-exchange scan: Wallex 339 accepted books, 0 qualifying triangles; Nobitex 574 accepted books, 0 qualifying triangles. Bulk Wallex response was HTTP 200, Cache MISS, explicit cache bypass; response-age bounds 1.191–2.191 seconds. Nobitex sampled timestamps were fresh. The 180-second freshness rule was not relaxed.
- Durable Paper audit reported 2 existing executions and 4 filled paired legs; Risk and ledger PnL both `17623.44398340` toman. Independent-process idempotency and three-leg PostgreSQL transaction/rollback fixtures passed.
- Order-journal recovery still reported `checked=2 unresolved=2 integrity_ok=True safe_to_submit=False`. Keep submission blocked; do not delete, rewrite, retry, cancel, or mark either record resolved without read-only exchange evidence and a separately reviewed reconciliation.

### Root-cause correction confirmed in source
- `unpacked/tests/test_postgres_order_store_integration.py` now reads only `SUPABASE_TEST_DB_URL` and constructs `PostgresExchangeOrderStore(dsn=TEST_DATABASE_URL)`.
- `.github/workflows/test-python.yml` passes only `SUPABASE_TEST_DB_URL` to the test step; it does not pass operational `SUPABASE_DB_URL` to unit tests.
- `unpacked/tests/test_workflow_safety_contract.py` asserts that the integration test and workflow cannot fall back to the operational DB variable.
- Commit `11d0d4ddbd06454df83ba9181d373e8b473f9a82` contains the regression contract. Validation Run 51898059730 passed it.
- No production rows, exchange orders, cancellations, transfers, or live settings were changed.

### Telegram and safety regression evidence
- Validation logs show strict checkpoint tests for string, float, and Boolean values all passed and failed closed without sending.
- Multipart recovery tests passed, including failure at part 25/29 and second-part failure; logs explicitly preserve the at-least-once duplicate caveat for ambiguous network delivery.
- Triangle tests passed for three filled legs, replay idempotency, restart recovery, shared daily-loss guard, and atomic PostgreSQL transaction/rollback.
- Cross-exchange and single-exchange scan paths remain separately tested; cache-hit and unavailable/invalid timestamps fail closed.

### Remaining blockers
1. Supply a genuinely separate `SUPABASE_TEST_DB_URL` and run the optional order-journal integration test; current run skipped it.
2. Keep the two known unresolved synthetic journal fixtures quarantined. Verify their origin/read-only exchange status, then plan a reviewed, narrowly scoped cleanup; no cleanup has occurred.
3. Diagnose the 41 Wallex recovery failures and 41 invalid books from this run without weakening validation.
4. Revalidate the Wallex WebSocket path; successful REST does not prove WebSocket availability.
5. Run consecutive scans against the same durable state and prove cross-run persistence.
6. Keep live order submission, cancellation, and transfers disabled.

### This run's disposition
- Existing code and safety fixes were validated; no new trading logic or threshold relaxation was introduced.
- This checklist update is documentation only. A new validation run for this documentation commit must complete before treating that new commit as CI-verified.
