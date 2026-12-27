# Technical review — 2026-12-27
## Wallex / Nobitex — READ-ONLY / PAPER only

Scope: branch `fix/wallex-triangle-freshness-paper` only. No main update, merge, live order, cancellation, withdrawal, transfer, or secret disclosure was performed.

## 1. Ref and ancestry verification
- Refreshed the branch listing; `fix/wallex-triangle-freshness-paper` exists.
- Compared main `7761e4081b9d8df52bd494520a47a12b2aa6ea65` with reviewed branch commit `54e4682f69df37af41531332a1d10d2590a95c70`.
- Result: ahead 382, behind 0; merge base is main. This is the last SHA independently resolved in this review; the branch listing endpoint returned branch names only, not a moving SHA.

## 2. Exact-head Python validation
- Run [51939374517](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51939374517), commit `54e4682`, completed success.
- Job `160586166443`; all executed steps succeeded. Authenticated read-only endpoint checks, compile, tests, imports, public REST smoke, and artifact upload passed.
- Log reports 308 tests in 7.301s, OK (skipped=1); Wallex BTCUSDT and Nobitex BTCUSDT public REST smoke both PASS.
- Artifact `python-validation-report`, ID `17907654576`, non-expired.
- The skipped optional PostgreSQL integration test did not run because `SUPABASE_TEST_DB_URL` was not configured. Do not count it as a passing DB integration test.

## 3. PostgreSQL test isolation audit
- Inspected `unpacked/tests/test_postgres_order_store_integration.py`, `.github/workflows/test-python.yml`, and `unpacked/tests/test_workflow_safety_contract.py`.
- The integration test now reads only `SUPABASE_TEST_DB_URL`, passes it explicitly to `PostgresExchangeOrderStore(dsn=...)`, and is skipped when absent.
- The static safety contract asserts that this test and the validation workflow do not fall back to operational `SUPABASE_DB_URL`.
- The regression contract passed in Run 51898059730. The live PostgreSQL fixture itself remains unverified until a genuinely separate test database is configured.

## 4. Autonomous workflow job audit
- Inspected Run [51898059739](https://github.com/Tttir01/Valex-nobitex-arb/actions/runs/51898059739), job `160455443003`.
- All 20 operational steps completed successfully: state restore, offline regression, cross-exchange scan, durable journal audit, fresh-process idempotency, rollback-only three-leg PostgreSQL fixture, separate single-exchange scan, state save, and diagnostics upload.
- This run is on code commit `11d0d4d`, not the later documentation commit `54e4682`; it is not an exact-head scan.

## 5. Artifact integrity
- Confirmed scanner artifact `arbitrage-read-only-agent-51898059739`, ID `17893165154`, non-expired, 57,034 bytes.
- Confirmed validation artifact ID `17907654576`, non-expired, created 2026-12-26.
- Artifact presence proves upload, not correctness of every underlying business result.

## 6. Telegram multipart outbox audit
- Inspected `unpacked/live/opportunity_notify.py` and `unpacked/tests/test_telegram_outbox_metadata.py`.
- Checkpoint must be a true integer; bool, float, and string values are rejected. Invalid metadata leaves the pending outbox untouched and sends nothing.
- Validation logs show the regression tests passed.
- Delivery remains at-least-once for the unconfirmed chunk when network acknowledgement is ambiguous; Telegram sendMessage provides no idempotency key. No exactly-once claim is made.

## 7. REST/cache/freshness audit
- Inspected `unpacked/live/exchanges.py` and `unpacked/live/single_exchange_scan.py`.
- Wallex bulk eligibility requires HTTP 200, explicit Cache MISS, finite bounded HTTP-age metadata, and request elapsed time within the 180-second gate.
- Individual fallback rejects Cache HIT, unknown cache status, non-200 responses, and malformed payloads.
- Triangle freshness tests reject unavailable timestamps, non-finite timestamps, and any leg older than 180 seconds.
- HTTP Date age is transport metadata, not an exchange-side order-book event timestamp.

## 8. Paper triangle persistence and risk audit
- Inspected `unpacked/live/triangle_paper.py`, `unpacked/live/triangle_paper_store_postgres.py`, `unpacked/live/risk.py`, and autonomous workflow configuration.
- With `TRIANGLE_PAPER_DB_REQUIRED=true`, the triangle execution path writes through `PostgresTrianglePaperStore`; the local JSON ledger branch is not the active triangle recording path in that mode.
- The workflow also restores/saves JSON state via Actions cache; that cache is not the authoritative durable PostgreSQL journal.
- Existing tests cover exactly three legs, atomic transaction/rollback, replay idempotency, and daily-loss controls. Operational multi-run persistence still needs direct proof.

## 9. Cross-exchange vs single-exchange evidence
- The latest complete autonomous run available in this review is Run 51898059739 on `11d0d4d`.
- Its single-exchange log reports Wallex 339 accepted books / 0 qualified triangles and Nobitex 574 accepted books / 0 qualified triangles.
- The same log reports 31 Wallex market-stat rejections and 0 fresh Wallex triangle candidates. The scanner summary and paper audit are in the attached run artifact.
- No new live market scan was started on `54e4682`; do not present the prior run as current-head market evidence.

## 10. Documentation and release-gate update
- This review file records the exact refs, run/job/artifact IDs, test outcome, scope limitations, and remaining gates.
- Public web search for the repository's latest public activity returned no repository-specific result. GitHub connector evidence above is the authoritative source for the linked repository.

## Remaining release blockers
1. Configure a dedicated `SUPABASE_TEST_DB_URL` and run the optional PostgreSQL order-journal integration test against that isolated database.
2. Keep the two known quarantined synthetic order-journal fixtures unresolved and `safe_to_submit=false` until an authorized read-only exchange reconciliation and separately reviewed cleanup plan exist.
3. Diagnose Wallex recovery failures and market-stat divergences without weakening validation.
4. Obtain a full autonomous scan on the exact current branch HEAD and multiple consecutive runs against the same durable state.
5. Verify deployed PostgreSQL persistence across independent runners.
6. Verify WebSocket operation; REST success does not prove WebSocket health.
7. Complete operator reconciliation for ambiguous Telegram sends.

## Disposition
The exact reviewed documentation commit passed Python validation. The latest full autonomous scan is older than that commit. Delivery criteria are not all met. Keep READ-ONLY/PAPER, keep live trading disabled, do not clear unresolved journal records automatically, and do not merge into main.
