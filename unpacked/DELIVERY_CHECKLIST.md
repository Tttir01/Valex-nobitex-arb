# Delivery gate checklist — Wallex / Nobitex (READ-ONLY / PAPER)

This checklist is a release gate, not a claim that the system is production-ready.
Scope is limited to Wallex and Nobitex. Live order placement, cancellation, withdrawal,
and transfer remain disabled.

## Verified on branch snapshot 0ef1c99fe99267571fe29d9115552e73e60988c4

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

Run: https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/50670754973
Head: 0ef1c99fe99267571fe29d9115552e73e60988c4
Workflow: Python validation
Job: validate — completed / success
Artifact: python-validation-report
Artifact report: compileall=0, poller compile=0, unit tests=0, imports=0,
API smoke=PASS, RESULT=PASS.

A successful Python validation run does not by itself satisfy the operational
multi-workflow, persistent-store, Telegram-delivery, or consecutive-run gates.
