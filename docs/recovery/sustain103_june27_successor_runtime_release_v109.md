# sustain103 June 27 successor runtime release v109

## Purpose and boundary

This candidate consolidates the corrected inherited-certificate selection path,
the accepted v108 runtime, the retirement-aware June 27 preflight, and an
append-only release-level source qualification after administrative registry
sequence 54. The original historical source map and the original June 27 failed
attempt remain unchanged. The release references the accepted 443-date prefix;
it does not copy, reconstruct, republish, or assume ownership of those outputs.

The release is scoped to batch `sustain103-june27-canary`, date `2023-06-27`,
`max-dates 1`, exceptional attempt `7762ceaa377644fd9b4ecda9a03e4f00`, and a
hard stop before June 28. It does not authorize a permit, lease, worker,
reconstruction, publication, or continuation. Fixture acceptance rehearsal is
not a genuine June 27 production acceptance.

## Qualification contents

The release manifest binds the original historical source-map digest, the
accepted 443-date proof, all runtime source hashes, and predecessor release
v108. The successor release source inventory is additive and distinct from the
historical source map. It includes the v101 one-date controller, v109
release-aware resolver, v105 administrative registry verifier/writer, and the
shared complete-certificate resolver. Other v108 runtime files are carried as
their exact accepted snapshot bytes.

The v105 administrative extension verifies and preserves registry events 1–54
then records one hash-bound six-event source-qualification lifecycle per
successor release. This candidate's isolated rehearsal uses an explicitly
fixture-only owner decision. It does not append to the canonical registry.

## Reproduce isolated validation

Run from the repository root with the repository virtual environment:

```powershell
.\.venv\Scripts\python.exe -B -m py_compile tools\workflow\governance\signalforge_admin_registry_successor_v105.py tools\workflow\historical_replay\sustain103_successor_runtime_release_resolver_v109.py tools\workflow\historical_replay\capacity_capped_production_recovery_batch_v101.py tools\workflow\historical_replay\sustain103_inherited_certificate_resolution_candidate_v100.py
.\.venv\Scripts\python.exe -B -m pytest -q tests\test_sustain103_admin_registry_successor_v105.py tests\test_sustain103_inherited_certificate_resolution_candidate_v100.py
$env:SUSTAIN103_V109_CANDIDATE_DIR = 'artifacts\current_run\sustain103_june27_successor_runtime_release_v109_candidate'
.\.venv\Scripts\python.exe -B -m pytest -q tests\test_sustain103_release_v109_acceptance_rehearsal.py
Remove-Item Env:\SUSTAIN103_V109_CANDIDATE_DIR
```

The complete inherited-date validation report and prior v100 preflight report
are separately retained in the candidate evidence directory. The rehearsal
must use an isolated copy of registry events 1–54 and must leave shared terminal
outputs unchanged.

## Owner source-qualification procedure

After independent review, the sole System Owner may record a separate
`SOURCE_QUALIFICATION` decision using the accepted v105 successor registry CLI.
The decision must bind the physical release ZIP digest, release manifest,
package manifest, source inventory, validation report, accepted-prefix proof,
predecessor v108 ZIP, recovery guide, exact registry predecessor head, and the
single-date scope above. It must explicitly state that production, permit,
lease, worker, reconstruction, publication, and continuation authority are
false.

The supported command shape is:

```powershell
.\.venv\Scripts\python.exe -B -m tools.workflow.governance.signalforge_admin_registry_successor_v105 qualify-successor-release --registry workflow\governance\decision_registry_v100 --decision <owner-decision.json> --repo . --source-root . --live-authorized
```

`--live-authorized` permits the CLI to append the already owner-authorized
administrative source-qualification decision only. It does not authorize
historical production. No live source decision has been recorded for this
candidate.

## Separate execution gates

After any source qualification is formally accepted, re-run only the supported
read-only one-date preflight. Permit and successor lease issuance require their
own applicable owner authorizations and governed commands. Worker launch and
June 27 reconstruction require a further explicit execution authorization.
Stop on any hash, source-map, registry, ownership, capacity, certificate, or
accepted-prefix mismatch. Do not proceed to June 28 or Stage 14 under this
candidate.
