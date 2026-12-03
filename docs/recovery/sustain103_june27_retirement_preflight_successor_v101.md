# sustain103 June 27 retirement-aware preflight successor v101

## Status and scope

This is an isolated, review-only successor package for the single June 27,
2023 preflight. It does not accept its own source transition, issue a permit,
create a lease, run a worker, or authorize reconstruction. The original
Gate 536/547 effective source map remains unchanged. The original June 27
FAILED_BLOCKED / UNKNOWN_PHASE attempt and its 1-of-1 ordinary attempt policy
are preserved.

The only controller source transition is from the v107-pinned
`capacity_capped_production_recovery_batch_v100.py` bytes to the exact physical
successor bytes in this package. It is scoped to batch
`sustain103-june27-canary`, date `2023-06-27`, `max_dates=1`, and the already
accepted base production source map. It cannot authorize the original failed
lease, another date, another batch, permit issuance, or production execution.

## Implemented interfaces

1. The original batch controller now uses the accepted
   `DispositionVolumeGovernance` reader both in its preflight/state constructor
   and in the spawned worker. This closes the parent/child reader mismatch.
   Retirement receipts and lease records are read through the existing
   governed implementation; no retirement rule was copied or bypassed.
2. `signalforge_admin_registry_successor_v103.py` adds one child source
   qualification lifecycle beneath the current June 27 admission gate. It
   requires the exact current sequence 42/head, binds one owner decision and
   the exact source evidence, and advances back to that same admission gate.
   Existing registry events are read-only. Live append requires the explicit
   command flag and a separate owner decision.
3. `sustain103_qualified_source_transition_resolver_v102.py` verifies that
   accepted subgate and composes it with the already accepted Gate 536/547
   source map. It reports the controller transition separately; the base
   effective source-map digest remains
   `a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4`.
4. `sustain103_june27_one_date_successor_v105.py` is an additive successor to
   v104 using the new resolver and registry reader. The existing source,
   prefix, capacity, permit, ownership, attempt, publication, and genuine
   acceptance guards remain in force. It delegates execution to the original
   controller/lifecycle; it does not synthesize accepted historical output.

## Isolated validation

Reproduce from the repository root with the repository virtual environment:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_retirement_aware_june27_preflight_v100 tests.test_sustain103_june27_retirement_source_gate_v103 -v
.\.venv\Scripts\python.exe -m py_compile tools\workflow\historical_replay\capacity_capped_production_recovery_batch_v100.py tools\workflow\governance\signalforge_admin_registry_successor_v103.py tools\workflow\historical_replay\sustain103_qualified_source_transition_resolver_v102.py tools\workflow\historical_replay\sustain103_june27_one_date_successor_v105.py
git diff --check
```

The tests use an isolated registry copied from the accepted first 42 events,
fixture retirement receipts, fixture frozen-date rows, and fixture capacity
state. They exercise the actual preflight CLI and one-date source-authority
entrypoints. They do not invoke reconstruction or acceptance. The real
`accept_production_date()` path remains guarded and is not represented as
qualified historical acceptance by these fixtures.

## Required separate owner source decision

The accepted registry is currently at sequence 42, head
`015f0e588eda4d7e08e30fe657c4eee621b3f0d3af6ebec5ca54bf330fc0a34a`, with
`ADMIN_SUSTAIN103_JUNE27_CANARY_ADMISSION_V100` active. The source transition
must be approved using the v103 `SOURCE_QUALIFICATION` child gate before live
preflight may run. The package includes a request template, not a decision.
The exact decision must name the final physical hashes in
`qualification/source_inventory.json` and `qualification/validation_report.json`
and explicitly deny permit, lease, and production authority.

After that separate owner decision is recorded, the existing v103 command is:

```powershell
.\.venv\Scripts\python.exe tools\workflow\governance\signalforge_admin_registry_successor_v103.py qualify-retirement-preflight-source --registry workflow\governance\decision_registry_v100 --decision <accepted-owner-decision.json> --live-authorized
```

Then the ordinary bounded preflight is run with exactly
`--batch-id sustain103-june27-canary --max-dates 1`. It must return only
`2023-06-27`, `PREFLIGHT_READY`, no lease, no worker, and no reconstruction.
The v105 `prepare` step creates a separate successor candidate manifest and
reference-only prefix record; it does not create a lease or execute a worker.

No live preflight, prepare, permit/lease issuance, or continuation was run for
this package. The separately approved exception, permit/lease, and live
continuation decisions remain independent. Stop on any changed registry head,
source identity, accepted-prefix record, original failed-attempt evidence,
capacity, ownership, or one-date scope.
