# sustain103 June 27 successor runtime release v110

## Purpose and scope

This isolated successor corrects the post-v109 preparation boundary for the
single date `2023-06-27` in batch `sustain103-june27-canary`, with
`max-dates=1` (CLI spelling: `max-dates 1`) and a hard stop before June 28. It preserves the accepted v109
release and its source bytes. The v110 preparation manifest is not a live
permit, lease, worker authorization, or production result.

This candidate does not authorize permit issuance, lease activation, worker
launch, reconstruction, publication, or production continuation.

The original June 27 attempt remains `FAILED_BLOCKED / UNKNOWN_PHASE`, attempt
1 of 1. The 443 accepted dates through June 26 remain reference-only and owned
by their original accepted leases. No accepted output is copied or reconstructed.

## Compatibility correction

The accepted v109 preparation adapter called the v102 registry verifier. That
verifier rejects v105 release events 55-60 as `REGISTRY_EVENT_FORMAT_INVALID`.
The v110 adapter calls the v110 release resolver, which uses the append-only
v106 registry successor. The v106 verifier preserves events 1-60 and validates
the immediate v109-to-v110 predecessor edge. It does not rewrite, strip, or
reinterpret earlier events. The original v109 resolver, registry, and adapter
remain unchanged.

The v106 registry keeps the v105 six-event lifecycle, hash-chain, owner,
source-inventory, ZIP, and evidence checks. Its v110 release path requires the
exact accepted v109 ZIP and manifest as immediate predecessor. It rejects a
stale sequence/head, any unrelated release number, and altered predecessor
evidence. It never grants production, permit, lease, worker, reconstruction,
publication, or continuation authority.

## Reproduce isolated validation

From the repository root in PowerShell:

```powershell
$env:SUSTAIN103_V110_BUILD_DIR = 'artifacts\current_run\.isolated\sustain103-postv109-20261029\build'
.\.venv\Scripts\python.exe -B -m py_compile tools\workflow\governance\signalforge_admin_registry_successor_v106.py tools\workflow\historical_replay\sustain103_successor_runtime_release_resolver_v110.py tools\workflow\historical_replay\sustain103_june27_one_date_successor_v110.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests\test_sustain103_june27_postv109_prepare_v110.py
.\.venv\Scripts\python.exe -B tools\workflow\historical_replay\build_sustain103_successor_runtime_release_v110.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests\test_sustain103_v110_release_acceptance.py
```

The preparation rehearsal uses a byte-exact copy of canonical registry events
1-60 and a byte-exact copy of the accepted June 27 `PREFLIGHT_READY` manifest.
It writes only below `artifacts/current_run/.isolated/`. It verifies the 443
accepted-date proof and referenced receipts/manifests/checkpoints but does not
rehash sealed archive payloads. The admission test uses a fixture-only owner
record confined to that isolated directory, validates the full manifest, then
proves execution rejects without the explicit live-continuation flag.

The release-acceptance rehearsal uses the accepted registry sequence-60 prefix
as a copy, extracts the candidate snapshot as `source_root`, and appends no
canonical events. It exercises the existing v106 `qualify-successor-release`
implementation using only a fixture-only decision. It verifies sequence 66,
the immediate v109 predecessor, and the source map after candidate acceptance.

## Owner source-qualification procedure

The isolated rehearsal is not an owner acceptance. After independent review,
the sole System Owner must record an immutable `SOURCE_QUALIFICATION` decision
for the exact v110 package ZIP, release manifest, package manifest, runtime
inventory, validation report, accepted-prefix proof, v109 predecessor ZIP,
recovery guide, and current registry predecessor (sequence 60, head
`b43befe584b6a8247eaa15065b1fbd6be7da4e998d26c059615fd471566ef4c3`). The
scope must state that all production, permit, lease, worker, reconstruction,
publication, and continuation authorities are false, and must identify release
110 and the one-date June 27 scope.

After that separate owner decision, use the existing CLI with the exact record
and hashes:

```powershell
.\.venv\Scripts\python.exe -B -m tools.workflow.governance.signalforge_admin_registry_successor_v106 qualify-successor-release --registry workflow\governance\decision_registry_v100 --decision <owner-source-qualification-decision.json> --repo . --source-root . --live-authorized
```

Verify the resulting chain using:

```powershell
.\.venv\Scripts\python.exe -B -m tools.workflow.governance.signalforge_admin_registry_successor_v106 verify --registry workflow\governance\decision_registry_v100 --repo . --source-root .
```

Only after accepted qualification may the documented read-only preparation
command run against the existing preflight manifest:

```powershell
.\.venv\Scripts\python.exe -B tools\workflow\historical_replay\sustain103_june27_one_date_successor_v110.py prepare --repo . --batch artifacts\current_run\537_capacity_capped_production_recovery_batch_v101\batches\sustain103-june27-canary\batch_manifest.json --registry workflow\governance\decision_registry_v100 --state artifacts\storage_governance\3638523009\admission_state_v100.json
```

Preparation still grants no live authority. Permit/lease issuance and live
June 27 execution require their separate existing owner decisions and governed
operations. Do not invoke `execute`, `controller`, or `worker` during source
qualification or preparation.
