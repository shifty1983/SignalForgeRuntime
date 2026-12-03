# June 27 Exceptional Attempt Owner Review Package v1.0.0

**Status: DEVELOPMENT CANDIDATE ONLY. NOT ACCEPTED, SOURCE-QUALIFIED, OR ACTIVE.**

## Decision requested

Review the narrowly scoped prospective amendment and isolated candidate below. This package does not record an owner decision or authorize production execution. Amendment acceptance, implementation qualification, an exact exceptional-attempt decision, permit issuance, and live continuation remain separate decisions.

## Proposed amendment

The proposal applies only to continuation `sustain103`, batch `sustain103_0056`, date `2023-06-27`, original lease `2b50fecb297b4d40bceb468eda1d5284`, original attempt `b6d0a70da88a4888903ee5d6734b9158`, and parent plan SHA-256 `b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c`.

It preserves the failed attempt as `FAILED_BLOCKED / UNKNOWN_PHASE`, count 1, `max_attempts=1`, `retry_dates=[]`, along with its worker registration, parent/batch/lease state, stop records, and failure evidence. It proposes one separately numbered exceptional attempt, with explicit lineage to the failed attempt. It does not infer that reconstruction did not begin, authorize same-attempt worker re-entry, or alter the ordinary attempt counter.

The current accepted administrative registry explicitly rejects exceptional recovery decisions. The current v103 storage/controller path rejects failed leases, reserves attempts under existing policy, and has no accepted-prefix import API. Those are real acceptance blockers; this candidate does not bypass them.

The read-only current-state reconciliation found 440 completed historical dates in the parent continuation through 2023-06-20, plus the three accepted dates in batch 0056 (June 21, June 23, June 26): **443 accepted dates must be carried into a replacement lineage without reconstruction**. The fixture currently covers only the three batch-local checkpoint entries and is not a complete accepted-prefix import. The original batch permit is expired (epoch `1792639876`, October 22, 2026); any future run needs a separately issued current permit.

## Candidate files and physical SHA-256

| Artifact | SHA-256 |
| --- | --- |
| `docs/governance/signalforge_june27_exceptional_attempt_amendment_candidate_v100.md` | `8c6fd9b8443d14ba68b2ffc0264dc0431a2b5cf75822a8e9193a5d849747b816` |
| `tools/workflow/governance/signalforge_exception_decision_extension_candidate_v101.py` | `fc827f6039d6c1a81d4e53040c02a541068b44a306c20b0e498fe6d8dfdd24ee` |
| `tools/workflow/historical_replay/sustain103_june27_exceptional_attempt_candidate_v100.py` | `831f9f46d8d3b46a4595f429800817e71b710b85aa8fab3e7c71d2fd9b2ac3a4` |
| `tests/test_sustain103_june27_exceptional_attempt_candidate_v100.py` | `5f6d26e46ec3835369d94f41162552cda9cb907f59931ea3f6d4c81a143f64fa` |
| `docs/governance/signalforge_june27_exceptional_attempt_validation_report_v100.json` | `53b42be0869456042885ed007228d196380a8592826f915a67d3847660006c95` |

These are the physical hashes verified for this candidate. Recompute them after any subsequent edits; they are not acceptance hashes until recorded by an authorized decision.

## Isolated validation

Command:

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_sustain103_june27_exceptional_attempt_candidate_v100.py
```

Result: **12 tests passed on Windows**. Coverage includes current-registry rejection of the new event type, candidate scope/hash/owner validation, a separate attempt identity with unchanged original attempt data, source and failure evidence checks, capacity/permit gates, PID/start-time ownership and PID reuse, interruption/idempotence of the exception receipt, prefix receipt/inventory verification, a 443-entry synthetic prefix-scale case, and a `.venv` subprocess importing `zstandard` and reporting its own process identity.

The initial default-sandbox run was blocked by `WinError 5` when newly created temporary directories were used. The successful run used temporary-write permission for isolated fixture files only. No live production records or accepted workflow records were written by the tests.

## Critical qualification gaps

1. The accepted registry does not accept `EXCEPTIONAL_ATTEMPT_AUTHORIZATION`; the separate extension is only a fixture candidate and does not complete the administrative lifecycle.
2. The synthetic 443-entry test verifies prefix-reference scale, but the actual 443 live accepted bundle/checkpoint inventory has not been bound, copied, or reconciled. It is not sufficient to seed a new continuation.
3. The prefix helper writes a verified `prefix_reference_manifest` and copied evidence only. It intentionally does **not** assert that a new lease's checkpoint or accounting accepts those dates. The existing `BatchController.verify_complete()` requires corresponding lease accounting and checkpoint records under that lease's accepted bundle root.
4. No isolated end-to-end test has exercised the original controller through exceptional-date publication, accepted checkpoint advancement, and transition to batch 0057. No new production controller/storage integration was implemented.
5. The existing permit is expired. No exact live permit or continuation command is supported by this package.

These are implementation/source-qualification blockers, not a reason to edit the original failed attempt or accepted prefix. Before live use, an accepted successor must add a narrowly bounded registry event/lifecycle and controller/storage prefix-import seam, then reproduce the full Windows flow with real accepted component boundaries and fixture-only calculations.

## Required independent gates after review

1. Owner accepts this prospective amendment and the exact successor implementation scope.
2. The successor registry/controller/storage sources and exact evidence are source-qualified through the accepted qualification process.
3. The owner records a distinct, immutable exception decision naming this exact original attempt and the separately numbered exceptional attempt, with `UNKNOWN_PHASE` preserved.
4. A separately issued permit binds the new run/lease, plan ancestry, source hashes, imported-prefix evidence, exact batch scope, expiry, capacity, and ordinary per-lineage attempt limits.
5. A separate explicit owner authorization permits live continuation.

Until all five gates and the end-to-end validation are complete, status is **BLOCKED_FOR_LIVE_EXCEPTION**. June 27 remains failed and unknown-phase; no recovery should be run from these candidate files.
