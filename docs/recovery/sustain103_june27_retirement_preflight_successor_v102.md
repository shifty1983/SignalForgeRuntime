# sustain103 June 27 retirement-aware preflight successor v102

## Status

Isolated source qualification and preflight rehearsal only. This package does
not accept the proposed source transition, create a live permit or lease, launch
a worker, or reconstruct June 27. The original June 27 failure remains
FAILED_BLOCKED / UNKNOWN_PHASE with its attempt count and identity unchanged.

The accepted Gate 536/547 effective production source map remains exactly
`a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4`. The new
subgate separately authorizes one corrected preflight-controller source pin;
it does not rewrite the old inventory or extend the old exceptional decision's
date, batch, retry, lease, or production scope.

## Changes

- The original bounded controller uses the existing
  `DispositionVolumeGovernance` reader in both parent admission/preflight and
  the fresh worker child. The legacy reader remains unchanged and continues to
  reject retirement-bearing state.
- `verify_predecessor()` accepts the historical controller hash only when the
  exact June 27 administrative source subgate is verified. It replaces that
  one hash in the derived preflight source pins and carries the verified
  transition reference into `batch_inventory`. Every other historical pin
  remains exact-match-only.
- The v103 administrative successor appends a six-record lifecycle at the
  existing 42-event head and advances back to the same admission gate. It
  rejects unrelated date/batch/source/owner/head/scope, corruption, duplicate
  or conflicting suffixes, and unapproved live writes.
- The v102 resolver composes that accepted source gate with the unchanged
  Gate 536/547 map. The v105 one-date controller delegates future execution to
  the original v103 controller and production lifecycle. The real result
  acceptance guard remains `REAL_SINGLE_PASS_RESULTS_REQUIRED` and is not
  exercised with synthetic historical results here.

## Reproduction

Run from the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_retirement_aware_june27_preflight_v100 tests.test_sustain103_june27_retirement_source_gate_v103 -v
.\.venv\Scripts\python.exe -m py_compile tools\workflow\historical_replay\capacity_capped_production_recovery_batch_v100.py tools\workflow\governance\signalforge_admin_registry_successor_v103.py tools\workflow\historical_replay\sustain103_qualified_source_transition_resolver_v102.py tools\workflow\historical_replay\sustain103_june27_one_date_successor_v105.py
.\.venv\Scripts\python.exe tools\workflow\governance\signalforge_admin_registry_successor_v103.py --help
.\.venv\Scripts\python.exe tools\workflow\historical_replay\sustain103_june27_one_date_successor_v105.py --help
git diff --check
```

The isolated integration invokes the actual controller CLI `main()` and its
real `verify_predecessor()` / source-transition helper against copied 42-event
prefix records and fixture predecessor pins. It substitutes only frozen-date
rows, accepted-date evidence, producer payload, and storage state. The
preflight selects only 2023-06-27 and records no lease, worker, or
reconstruction. Separate tests exercise retirement receipt integrity,
capacity accounting, and pending-event recovery. No accepted dates are copied
or reconstructed by the tests.

## Minimum source decision still required

The production registry is still at sequence 42/head
`015f0e588eda4d7e08e30fe657c4eee621b3f0d3af6ebce5ca54bf330fc0a34a`, with
`ADMIN_SUSTAIN103_JUNE27_CANARY_ADMISSION_V100` active. Before live preflight,
the sole System Owner must approve the exact package evidence and the v103
`SOURCE_QUALIFICATION` decision request. The request binds the original head,
this one controller path and prior/successor hashes, the unchanged base source
map, and denies permit, lease, retry, and production authority.

After the owner decision exists at the requested immutable path, the supported
administrative append is:

```powershell
.\.venv\Scripts\python.exe tools\workflow\governance\signalforge_admin_registry_successor_v103.py qualify-retirement-preflight-source --registry workflow\governance\decision_registry_v100 --decision artifacts\current_run\sustain103_june27_retirement_preflight_successor_v102\source_transition_owner_decision.json --live-authorized
```

Then the bounded preflight command is:

```powershell
.\.venv\Scripts\python.exe tools\workflow\historical_replay\capacity_capped_production_recovery_batch_v100.py --preflight --batch-id sustain103-june27-canary --max-dates 1
```

It must return only 2023-06-27, one date, no lease, and no execution. The v105
`prepare` operation then produces a separate successor manifest and a
reference-only accepted-prefix record; neither starts production. A later live
run requires the separately bound owner authorization and explicit
`execute --live-authorized`; that operation is the point at which the original
controller admits the successor lease and launches the one-date worker. No
permit issuance, prepare, or execution command has been run against production
state in this task.

## Limits

The fixture preflight does not establish successful genuine June 27
reconstruction or publication. The 443-date accepted prefix, all original
source pins, June 26 receipt, original June 27 failure record, registry, and
Stage 15 workflow remain protected. The previous v107 35-test report is only
predecessor evidence for unchanged bytes; this successor's 19 focused tests
and direct CLI checks cover the changed seam.
