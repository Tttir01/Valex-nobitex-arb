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
