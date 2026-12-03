# sustain103 June 27 successor runtime release v108 (final candidate)

Status: isolated source-qualification candidate only. No live recovery has been executed. No source decision was
appended to the canonical administrative registry. No live preflight, permit,
lease, worker, reconstruction, or continuation was run.

## Bound scope

This complete executable source set is limited to the already authorized
exceptional lineage for batch `sustain103-june27-canary`, date `2023-06-27`,
and `max-dates 1`, with a hard stop before `2023-06-28`. The original failed
attempt `b6d0a70da88a4888903ee5d6734b9158` remains
`FAILED_BLOCKED / UNKNOWN_PHASE`, attempt 1 of 1, `max_attempts=1`,
`retry_dates=[]`. The separately authorized exceptional attempt identity is
`7762ceaa377644fd9b4ecda9a03e4f00`.

The historical source map remains
`a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4`. The
443-date accepted prefix through June 26 is represented only by immutable
references; this successor does not copy, reconstruct, republish, account for,
or claim ownership of those outputs. Existing governed accepted-date
accounting continues to be read from storage governance during admission.

The release includes the one-date controller, release-aware resolver,
retirement-aware storage reader integration, predecessor-pin compatibility,
registry successor, dependencies, tests, and this operating guide. Its 109
predecessor comparisons retain their exact scopes: 107 historical pins, the
Gate 536 test-dependency transition, and the Gate 547 storage transition.

## Reproducible isolated validation

From the repository root, using the project virtual environment:

```powershell
.\.venv\Scripts\python.exe -B -c "import json,pathlib; rows=json.loads(pathlib.Path(r'artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final/source_inventory_v108.json').read_text(encoding='utf-8'))['sources']; [compile(pathlib.Path(x['path']).read_bytes(),x['path'],'exec') for x in rows]; print('COMPILE_OK',len(rows))"
.\.venv\Scripts\python.exe -B -m py_compile tools\workflow\governance\signalforge_admin_registry_successor_v104.py tools\workflow\historical_replay\sustain103_successor_runtime_release_resolver_v108.py tools\workflow\historical_replay\capacity_capped_production_recovery_batch_v100.py tools\workflow\historical_replay\sustain103_june27_one_date_successor_v105.py tests\test_sustain103_successor_runtime_release_v108.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests\test_sustain103_successor_runtime_release_v108.py
```

The Windows subprocess preflight test appends only to an isolated copy of
registry events 1-48 and uses fixture storage. It exercises the actual
controller preflight and release resolver, verifies inherited references and
legacy accepted two-pass canary outputs read-only, selects only June 27, and
stops before lease creation or execution. Fixture accepted-date membership
used to model already-accounted historical dates is explicitly not production
acceptance evidence. No historical calculations are run.

## Separate owner source decision

The sole System Owner must separately approve one immutable
`SOURCE_QUALIFICATION` decision that binds the physical release ZIP digest,
release manifest, package manifest, complete source inventory, 109-comparison
inventory, accepted-prefix proof, validation report, this guide, registry
predecessor sequence 48/head, and June 27 exceptional lineage. The decision
must explicitly grant no permit issuance, lease activation, reconstruction,
worker launch, publication, or continuation authority. Approval is not
implied by this candidate or its fixture tests.

After that decision is explicitly recorded, use the supported registry CLI
with the candidate decision record:

```powershell
.\.venv\Scripts\python.exe -B -m tools.workflow.governance.signalforge_admin_registry_successor_v104 qualify-successor-release --repo . --source-root . --registry workflow\governance\decision_registry_v100 --decision artifacts\current_run\sustain103_june27_successor_runtime_release_v108_final\owner_source_qualification_decision.json --live-authorized
```

The command is not authorized by this candidate-development task. Stop on any
registry-head, owner-identity, scope, or hash mismatch.

## Conditional read-only preflight

Only after the complete source qualification is accepted and the accepted
release source snapshot has been installed byte-for-byte, the separately
supported non-executing command is:

```powershell
.\.venv\Scripts\python.exe -B tools\workflow\historical_replay\capacity_capped_production_recovery_batch_v100.py --preflight --batch-id sustain103-june27-canary --max-dates 1
```

Expected selection is exactly `2023-06-27`, with a hard stop before
`2023-06-28`, no permit or lease creation, no worker, and no reconstruction.
This does not authorize `prepare`, permit issuance, lease activation, worker
launch, publication, or execution. Each requires its existing separate
operator decision.


