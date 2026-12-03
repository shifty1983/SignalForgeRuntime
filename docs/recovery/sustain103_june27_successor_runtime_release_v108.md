# sustain103 June 27 successor runtime release v108

Status: isolated qualification candidate only. No live recovery or production
execution has been run for this candidate. This release has no live
registry acceptance, permit, lease, or execution authority. It does not alter
the original failed June 27 attempt or the accepted 443-date prefix.

## Bound release scope

The release is limited to the already authorized exceptional lineage for
`sustain103-june27-canary`, historical date `2023-06-27`, and `max-dates 1`.
The hard stop is before `2023-06-28`. The original failed attempt remains
`b6d0a70da88a4888903ee5d6734b9158`, `FAILED_BLOCKED / UNKNOWN_PHASE`, attempt
1 of 1, `max_attempts=1`, `retry_dates=[]`. The separately authorized
exceptional attempt identity remains
`7762ceaa377644fd9b4ecda9a03e4f00`.

The historical source map remains
`a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4`. The 443
accepted dates through June 26 are immutable references only. The successor
does not copy, reconstruct, republish, re-account, or claim ownership of their
outputs. The 109 predecessor comparisons are individually package-bound:
107 original pins, one Gate 536 test-dependency transition, and one Gate 547
storage transition. The two accepted transitions retain their original narrow
scopes.

## Registry successor

`signalforge_admin_registry_successor_v104.py` verifies events 1-42 using the
accepted verifier, verifies the immutable accepted events 43-48 and their
evidence, then appends exactly one six-event SOURCE_QUALIFICATION lifecycle
(sequences 49-54) to the existing registry. The new decision binds the release
ZIP, package manifest, release manifest, full source inventory, all 109
predecessor evidence bytes, validation report, accepted-prefix proof, guide,
the 48-event predecessor head, and exact June 27 lineage. The append grants no
permit, lease, reconstruction, or live execution authority.

The writer supports isolated roots under `artifacts/current_run/.isolated` or
`artifacts/srjpf`. The canonical registry requires the explicit
`--live-authorized` switch and a separately recorded owner decision. The
commands below are for a future separately authorized owner operation; they
were not run against the canonical registry for this candidate.

## Reproducible validation

From the repository root, with the project venv:

```powershell
.\.venv\Scripts\python.exe -B -m py_compile tools\workflow\governance\signalforge_admin_registry_successor_v104.py tools\workflow\historical_replay\sustain103_successor_runtime_release_resolver_v108.py tools\workflow\historical_replay\capacity_capped_production_recovery_batch_v100.py tools\workflow\historical_replay\sustain103_june27_one_date_successor_v105.py tests\test_sustain103_successor_runtime_release_v108.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests\test_sustain103_successor_runtime_release_v108.py
```

The tests use isolated copies of the 48-event registry and fixture storage.
They never write to the canonical registry, create a live permit/lease, launch
a production worker, or reconstruct historical data. Fixture storage and
synthetic retirement records are explicitly test inputs; the qualified
production reader, controller preflight body, release resolver, registry
writer, and Windows subprocess boundary are exercised as identified in the
validation report.

## Owner decision and append command

Before running the command, the sole System Owner must create and record an
immutable `SOURCE_QUALIFICATION` owner decision whose `scope` matches the
release fields enumerated by the V104 validator. The decision must identify
the actual release ZIP SHA-256 and all evidence hashes in the generated
validation report. The decision must explicitly grant no production,
permit-issuance, lease-activation, reconstruction, or continuation authority.
The current candidate's exact values are in
`artifacts/current_run/sustain103_june27_successor_runtime_release_v108/`.

After separately recording that decision, and only after independently
rechecking the 48-event predecessor head and candidate hashes, the supported
append command is:

```powershell
.\.venv\Scripts\python.exe -B -m tools.workflow.governance.signalforge_admin_registry_successor_v104 qualify-successor-release --repo . --source-root . --registry workflow\governance\decision_registry_v100 --decision artifacts\current_run\sustain103_june27_successor_runtime_release_v108\owner_source_qualification_decision.json --live-authorized
```

Expected successful result: six events appended, registry sequence 54,
`release_accepted=true`, active gate returned to
`ADMIN_SUSTAIN103_JUNE27_CANARY_ADMISSION_V100`, and zero pending writes. The
command is not authorized by this candidate's development/testing request.

## Subsequent preflight only

After acceptance, the complete release source snapshot must be deployed as a
single source set so the controller, resolver, and one-date wrapper hashes
match the accepted release manifest. A non-executing, one-date preflight can
then be invoked with:

```powershell
.\.venv\Scripts\python.exe -B tools\workflow\historical_replay\capacity_capped_production_recovery_batch_v100.py --preflight --batch-id sustain103-june27-canary --max-dates 1
```

This preflight must report only `2023-06-27`, a hard stop before June 28,
no recovery execution, and no lease or worker. It may write a preflight
manifest under the controller's artifact boundary. It does not authorize
`prepare`, permit issuance, lease activation, `execute`, worker launch, or
historical reconstruction. Each of those remains a distinct later decision.

Stop on a registry-head mismatch, any hash/source-map mismatch, nonzero
pending-write count, conflicting owner/worker, changed retirement evidence,
capacity-floor failure, unexpected selected date, or any request to extend
the date boundary.
