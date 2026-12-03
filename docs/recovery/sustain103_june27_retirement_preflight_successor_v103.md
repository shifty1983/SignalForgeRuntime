# sustain103 June 27 retirement-aware preflight successor v103

## Status

Review candidate only. It does not accept a source transition, run live
preflight, issue a permit, create a lease, launch a worker, or reconstruct June
27. It preserves the original June 27 FAILED_BLOCKED / UNKNOWN_PHASE attempt,
its worker registration, count 1, `max_attempts=1`, and `retry_dates=[]`.

The Gate 536/547 production source map remains
`a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4`. A new
administrative source subgate qualifies only the retirement-aware controller
bytes for `sustain103-june27-canary`, `2023-06-27`, `max_dates=1`. The proposed
source decision denies live, permit, and lease authority.

## Exact path

- The parent preflight/controller and its spawned worker both use the existing
  `DispositionVolumeGovernance` implementation.
- The original `verify_predecessor()` continues exact verification of every
  historical source pin. One mismatch is permitted only for the exact
  controller path and old v107 hash, and only after the v103 source gate
  verifies the accepted 42-event head and exact successor hash. The resulting
  permit records that transition reference; all other hashes remain unchanged.
- The six-event child source lifecycle returns the active administrative gate
  to `ADMIN_SUSTAIN103_JUNE27_CANARY_ADMISSION_V100`. It cannot skip gates or
  alter the original 42 records.
- The v102 resolver verifies that child gate while retaining the original
  effective source-map digest. The v105 successor entrypoint then calls the
  original controller and production lifecycle. Genuine output acceptance
  still uses the original validators; no fixture result is treated as a
  historical result.

## Validation

Run in PowerShell from the repository root:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_retirement_aware_june27_preflight_v100 tests.test_sustain103_june27_retirement_source_gate_v103 -v
.\.venv\Scripts\python.exe -m py_compile tools\workflow\historical_replay\capacity_capped_production_recovery_batch_v100.py tools\workflow\governance\signalforge_admin_registry_successor_v103.py tools\workflow\historical_replay\sustain103_qualified_source_transition_resolver_v102.py tools\workflow\historical_replay\sustain103_june27_one_date_successor_v105.py
.\.venv\Scripts\python.exe tools\workflow\governance\signalforge_admin_registry_successor_v103.py --help
.\.venv\Scripts\python.exe tools\workflow\historical_replay\sustain103_june27_one_date_successor_v105.py --help
git diff --check
```

The 19 Windows tests call the actual controller CLI and `verify_predecessor()`
against an isolated prefix/source-transition fixture, and verify an exact
June 27-only preflight. Fixture boundaries provide the frozen rows, accepted
date listing, configuration payload, and capacity state. Retirement receipt
integrity, active/closed/failed/retired reservation treatment, the 70 GiB floor,
and 5 GiB reserve are tested. Direct-script CLI imports pass with `PYTHONPATH`
removed. No real reconstruction, worker, publication, acceptance, or lease
admission was executed.

## Separate owner source-qualification decision

The verified current administrative state is sequence 42, head
`015f0e588eda4d7e08e30fe657c4eee621b3f0d3af6ebce5ca54bf330fc0a34a`, with
`ADMIN_SUSTAIN103_JUNE27_CANARY_ADMISSION_V100` active and no pending writes.
The exact package request is a draft, not an owner decision. After explicit
owner approval and creation of the immutable decision at
`artifacts/current_run/sustain103_june27_retirement_preflight_successor_v103/source_transition_owner_decision.json`,
the supported append command is:

```powershell
.\.venv\Scripts\python.exe tools\workflow\governance\signalforge_admin_registry_successor_v103.py qualify-retirement-preflight-source --registry workflow\governance\decision_registry_v100 --decision artifacts\current_run\sustain103_june27_retirement_preflight_successor_v103\source_transition_owner_decision.json --live-authorized
```

Verify the resulting chain, then run the one-date preflight:

```powershell
.\.venv\Scripts\python.exe tools\workflow\governance\signalforge_admin_registry_successor_v103.py verify --registry workflow\governance\decision_registry_v100
.\.venv\Scripts\python.exe tools\workflow\historical_replay\capacity_capped_production_recovery_batch_v100.py --preflight --batch-id sustain103-june27-canary --max-dates 1
```

The expected preflight selects only June 27 and creates no lease or worker.
Then v105 `prepare` creates a distinct one-date candidate manifest and
reference-only accepted-prefix record; it does not execute. The existing
v105 `execute --live-authorized` operation requires a separate
`LIVE_PRODUCTION_CONTINUATION` owner record bound to the exact prepared plan,
permit, exception decision, source map, and prefix reference. The original
controller performs permit admission/lease creation only when that separately
authorized execution starts; there is no separate permit-issuance command in
this successor.

No canonical registry write, live preflight, prepare, lease, permit, worker,
or production continuation was performed here. Do not reconstruct any of the
443 accepted dates or infer genuine June 27 acceptance from fixture tests.
