# sustain103 June 26 reader-validation recovery

> **Current continuation status (read-only reconciliation, 2026-10-22):** June 26 is `COMPLETE_ACCEPTED` and `PUBLISHED`; checkpoint generation is 3 and publication, accounting, and checkpoint reference acceptance receipt `ec5e2b2216b300bbde3203c652eba2e7b3d90cfc2547251134fcbd3f346e657a`. The parent and batch 0056 are `RUNNING`, and lease `2b50fecb297b4d40bceb468eda1d5284` is `BETWEEN_DATES`. The next dates are June 27, 28, 29, 30, and July 3, 2023. The original BOUNDED_BATCH permit expired at `2026-10-22T03:31:16Z`; the existing publication-only renewal cannot authorize these dates. No sustained renewal has been issued and sustained continuation has not been run. Recheck live state, ownership, capacity, and expiry immediately before either separately authorized operation.

The current batch-0056 sequence is in the final section below. Earlier June 26 disposition and publication procedures in this historical recovery record are retained as evidence and must not be repeated.

## Scope and current evidence

This procedure addresses the June 26, 2023 prepublication reader-validation stop in the existing SignalForge v103 continuation. Stage 02-13 reconstruction completed and produced a worker result plus 19 sealed publication-staging archives. The original reader attempted to materialize `construction.jsonl.zst` into the legacy `reader/construction.jsonl` path and stopped with `PermissionError: [WinError 5] Access is denied.` The denied Windows operation has not been identified. This recovery does not attribute the error to antivirus, a file lock, or an ACL without new evidence.

The procedure is pinned to:

| Item | Identity |
| --- | --- |
| Continuation | `sustain103` |
| Parent manifest | `artifacts/current_run/536_capacity_capped_production_recovery_batch_v100/continuations/sustain103/run_manifest.json` |
| Parent plan SHA-256 | `b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c` |
| Batch | `sustain103_0056` |
| Batch plan SHA-256 | `a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903` |
| Lease | `2b50fecb297b4d40bceb468eda1d5284` |
| Historical date | `2023-06-26` |
| Attempt | `124e79d3ffdd48beb90312c70f454d54` (attempt count 1; maximum 1) |
| Failed parent manifest digest | `15e2688ad609d52120686f19ebd3a449d9a32810922893ce174b4462d1a28e3b` |
| Failed batch manifest digest | `7c6b25f349ce06e88098f721e931d2bd3274777e33944535a91f4258280aa463` |
| Failed lease digest | `b353da131ec0262c3c23bddf9c6e2172df8081b8862a60b740ac1aa5ad193b32` |
| Stop record SHA-256 | `3b857342ce6cdae50ca55b88d85619bc9529c4d4e59e757fda6d7edfc20eeea8` |
| Pre-recovery checkpoint | generation 2; June 21 and June 23 accepted |

The original June 26 attempt has a sealed worker result and 19 sealed archives. The incomplete reader file is registered `PENDING_NO_AUTHORITY`; its observed file identity and hash are pinned by the adapter. Its registry reservation differs from its physical byte count. The disposition records both values. The file is never treated as semantically verified reader output.

The two earlier acceptance receipts and checkpoint generation 2 are preserved as immutable evidence. If publication recovery succeeds, the existing publisher advances the checkpoint once to generation 3. The acceptance receipt, accounting record, and checkpoint must agree on the same June 26 receipt hash.

## Authorization boundaries

Three separate operator approvals are required:

1. `--authorize-reader-disposition` authorizes only the failed-state disposition. It writes an immutable disposition receipt and restores the existing parent, child, and lease control states while preserving the original attempt ID and count. It does not authorize publication, a retry, or sustained production.
2. `--authorize-publication-recovery` authorizes reuse of the existing worker output and sealed archives through the original reader validator and publisher. It can reclassify the partial reader bytes as byte-integrity evidence, create a separate reader generation, publish the accepted bundle, account for it, advance the checkpoint, and finalize the batch date. It cannot launch a worker or reconstruct a date.
3. `--authorize-sustained` on the original v103 controller authorizes continued production after June 26 has been durably accepted.

The original batch 0056 `BOUNDED_BATCH` permit is pinned to this batch and has `max_attempts=1` with no retry dates. It expired at `2026-10-22T03:31:16Z`. The batch 0054 sidecar is bound to another lease and cannot authorize this batch. The narrowly scoped batch 0056 renewal below is publication-only, immutable, and separate from the original permit. Capacity, source-binding, ownership, storage-floor, and expiry checks run again before renewal and publication.

## Retirement-aware governance reader

The failed disposition invocation stopped while constructing the storage-governance reader, before it entered the June 26 disposition. The admission state contains one immutable failed-retirement reference for the separate run `capacity_capped_v100_qualified_002`. The generic v100 reader deliberately rejects any state containing such references with `FAILED_RETIREMENT_READER_UPGRADE_REQUIRED`.

The existing v103 continuation binds `DispositionVolumeGovernance`, which validates retirement receipt identity, digest, policy, and immutable failed-lease contents while denying operations on retired leases. The June 26 adapter now uses that same v103-bound governance factory and batch controller. It checks the active batch permit's `failed_lease_disposition_sha256` and `failed_lease_guard_amendment_sha256` against the existing v103 bindings. The retired lease and receipt are not changed, removed, or used to authorize June 26.

If the referenced retirement receipt is missing, corrupt, or no longer matches its original failed lease, the v103 reader remains fail-closed. The observed blocker did not change the parent, batch, active lease, attempt, checkpoint, accepted receipts, or June 26 outputs; the adapter only reported the failure in terminal output.

## Recovery behavior

The adapter at `tools/workflow/historical_replay/sustain103_june26_reader_recovery_v100.py` is pinned to the identities above. Before disposition it checks the failed manifests, lease and attempt, stop record, checkpoint and earlier receipts, source pins, worker result, partial reader file, and archive inventory. Before reuse it validates each sealed archive's native file identity and stored hash, then checks its decoded byte count and raw hash.

Disposition preserves the partial reader at its original path. After separate publication authorization, the adapter seals its exact bytes and marks them as evidence with `BYTE_INTEGRITY_ONLY_NO_READER_SEMANTIC_AUTHORITY`. It then materializes verified inputs under a new, attempt-specific `reader_recovery` generation. Interrupted generations are preserved with immutable evidence or reused only when all output hashes, native identities, and archive keeper bindings match. Unknown or altered files stop recovery.

The unchanged `reader_validation` function is run against those separate files. It checks JSON/JSONL decoding, construction-to-retained-row source coverage, and the Stage 13 retained count. No Stage 14 calculation or orchestrator runs. The existing `ProductionRecoveryLifecycle.accept_production_date`, metadata publication, atomic bundle publisher, checkpoint, accounting, cleanup, and batch acceptance routines own publication. A failed or interrupted operation must be rerun only through this same governed recovery command after inspecting its durable state; do not manually edit a manifest, lease, checkpoint, receipt, permit, or file.

## Batch 0056 publication-only permit renewal

This is a separate operator authorization from disposition and publication. It writes one immutable sidecar under the existing storage-governance volume. It does not edit the original permit, lease, manifest, checkpoint, disposition receipt, or accepted evidence. The sidecar is bound to the exact live lease snapshot, batch and parent manifests/plans, all source pins, the June 21/23 checkpoint and receipts, disposition receipt, archive inventory, worker result, attempt count, and recovery adapter/issuer code hashes.

The grant is `PUBLICATION_RECOVERY_ONLY` for June 26, 2023. It does not authorize a worker, reconstruction, retry, a later batch date, or sustained continuation. Publication still requires the separate `--authorize-publication-recovery` flag. Do not use the batch 0054 renewal sidecar.

This command mutates only the new immutable permit-renewal sidecar and the standard shared terminal result files. It requires a separate renewal authorization. The seven-day expiry is computed when the command runs and must be within 30 days of issuance.

```powershell
$Python = '.venv\Scripts\python.exe'
$RenewalAdapter = 'tools\workflow\historical_replay\sustain103_batch0056_publication_permit_renewal_v100.py'
$ParentPlanSha256 = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
$BatchPlanSha256 = 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903'
$LeaseId = '2b50fecb297b4d40bceb468eda1d5284'
$AttemptId = '124e79d3ffdd48beb90312c70f454d54'
$DispositionPath = 'artifacts\storage_governance\3638523009\reader_recovery_dispositions\sustain103_0056_2023-06-26_124e79d3ffdd48beb90312c70f454d54.json'
$Disposition = Get-Content -LiteralPath $DispositionPath -Raw | ConvertFrom-Json
$DispositionSha256 = $Disposition.sha256
if (-not $DispositionSha256) { throw 'Disposition receipt missing; stop.' }
$ExpiresEpoch = [DateTimeOffset]::UtcNow.AddDays(7).ToUnixTimeSeconds()
$OperatorIdentity = Read-Host 'Operator identity authorizing batch 0056 publication-only permit renewal'
& $Python -B $RenewalAdapter --issue-renewal --authorize-renewal --authorized-by $OperatorIdentity --expires-epoch $ExpiresEpoch --parent-plan-sha256 $ParentPlanSha256 --batch-plan-sha256 $BatchPlanSha256 --lease $LeaseId --attempt-id $AttemptId --disposition-sha256 $DispositionSha256
if ($LASTEXITCODE -ne 0) { throw 'Permit renewal blocked; stop and inspect emitted evidence.' }
```

Expected decision: `SUSTAIN103_BATCH0056_PUBLICATION_RENEWAL_ISSUED`. Repeating the same operator and expiry reuses the identical sidecar. Conflicting issuance is rejected; interrupted `.pending.*` files are preserved. Stop if the result has any scope other than publication-only or claims publication/sustained authorization.

## Ordered operator procedure

Run PowerShell from the repository root. First inspect current state, free capacity, and the original permit expiry. The original BOUNDED_BATCH permit is expected to be expired; renewal issuance must confirm that exact bound permit. Stop if the parent, child, lease, attempt, source pins, checkpoint, receipts, partial-reader file, worker result, or archive identities differ from the pinned specification; if a controller or worker owns the lease; if the new publication-only renewal is missing, invalid, or expired at publication time; or if capacity checks fail.

### 1. Failed-state disposition

**Already applied and accepted for the live state covered by this guide. Do not rerun `--apply-disposition`.** The immutable disposition receipt is a required input to renewal and publication recovery. Verify the receipt and current manifests read-only; if its hash or bindings differ, stop. No additional disposition authorization or mutation is part of this procedure.

### 2. Reconcile publication from existing outputs

This command mutates storage-governance state for the preserved reader bytes and new reader generation, writes the normal acceptance receipt and publication intent, publishes the existing archives, updates accounting and checkpoint generation, cleans only eligible governed scratch, and records June 26 acceptance in the batch manifest. It never launches a worker or reconstructs Stage 02-13.

```powershell
$Python = '.venv\Scripts\python.exe'
$Adapter = 'tools\workflow\historical_replay\sustain103_june26_reader_recovery_v100.py'
$RunManifest = 'artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\continuations\sustain103\run_manifest.json'
$BatchManifest = 'artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\batches\sustain103_0056\batch_manifest.json'
$ParentPlanSha256 = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
$BatchPlanSha256 = 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903'
$LeaseId = '2b50fecb297b4d40bceb468eda1d5284'
$AttemptId = '124e79d3ffdd48beb90312c70f454d54'
$DispositionPath = 'artifacts\storage_governance\3638523009\reader_recovery_dispositions\sustain103_0056_2023-06-26_124e79d3ffdd48beb90312c70f454d54.json'
$Disposition = Get-Content -LiteralPath $DispositionPath -Raw | ConvertFrom-Json
$DispositionSha256 = $Disposition.sha256
if (-not $DispositionSha256) { throw 'Disposition receipt missing; stop.' }
$RenewalPath = 'artifacts\storage_governance\3638523009\permit_renewals\sustain103_batch0056_publication_2b50fecb297b4d40bceb468eda1d5284.json'
$Renewal = Get-Content -LiteralPath $RenewalPath -Raw | ConvertFrom-Json
$RenewalSha256 = $Renewal.sha256
if (-not $RenewalSha256) { throw 'Publication-only renewal missing; stop.' }
& $Python -B $Adapter --recover-publication --authorize-publication-recovery --run $RunManifest --batch $BatchManifest --plan-sha256 $ParentPlanSha256 --batch-plan-sha256 $BatchPlanSha256 --lease $LeaseId --attempt-id $AttemptId --disposition-sha256 $DispositionSha256 --renewal $RenewalPath --renewal-sha256 $RenewalSha256
if ($LASTEXITCODE -ne 0) { throw 'Publication recovery blocked; stop and inspect the emitted evidence.' }
```

Expected decision: `SUSTAIN103_JUNE26_PUBLISHED_FROM_SEALED_OUTPUTS`. Verify that the returned acceptance receipt is referenced by checkpoint generation 3, volume accounting, and the batch manifest; June 21 and June 23 remain unchanged. Stop if a reconstruction/worker marker appears, any receipt or source binding differs, or the checkpoint is not exactly the expected next generation.

### 3. Resume the original sustained continuation

This is a separate production authorization. It uses the original v103 controller and the original continuation plan. It does not use a renewal sidecar. It may reconstruct future, not-yet-accepted dates under the existing governed permits.

```powershell
& $Python -B 'tools\workflow\historical_replay\continuous_production_recovery_v103.py' --execute --run $RunManifest --plan-sha256 $ParentPlanSha256 --resume --authorize-sustained
if ($LASTEXITCODE -ne 0) { throw 'Sustained continuation blocked; stop and inspect the emitted evidence.' }
```

The publication-only renewal in this guide does not authorize this continuation command. Batch 0056's original permit is expired. Do not run this command until a separately governed authorization for subsequent sustained processing is established and validated. Any additional disposition, permit issuance/renewal, retry, or recovery adapter requires its own governed review and authorization.

## Validation and non-execution notice

The focused Windows test suite exercises the actual direct-script import and CLI boundary, receipt and source-binding rejection, live/stale/reused PID ownership, permit and capacity rejection, original reader validation, altered partial bytes, archive stored/decoded hash failures, disposition interruption/idempotence, and injected WinError 5 failures at file create, write, flush, close, replace, and recovery boundaries. File-operation failures are injected in isolated subprocess fixtures; they do not assert an antivirus or ACL cause.

**Live disposition, publication recovery, and sustained continuation have not been executed.** This guide does not authorize those actions by itself. Obtain and record each separate operator approval before running its command.

## Baseline comparison repair

The June 26 prepublication preflight now treats the immutable disposition snapshot as the baseline for prior cleanup and metadata publication. A previously deleted artifact is accepted only when its full registered record is unchanged, including its artifact ID, path, file identity, hashes, deletion state, and authority fields. A previously present metadata-publication key is accepted only when its complete value is unchanged. Missing, changed, or newly introduced unrelated records remain blocked. A new June 26 scratch deletion still requires a `PUBLISHED` intent and a June 26 checkpoint entry; the active receipt key still passes the existing attempt, permit, policy, manifest, source, native-file, and acceptance checks. The original disposition receipt pins the pre-fix adapter SHA-256 `16bb25879464f020b1cbc5554d0718e1db95f3a80a70a0d3fd75ce30da9d61`; that one exact issuer hash remains allowlisted so the immutable receipt can be verified. Other adapter hashes remain rejected, and recovery runs the corrected checks.

Focused validation on the dedicated recovery worktree passed all 25 tests in `tests/test_sustain103_june26_reader_recovery_v100.py`. Coverage includes unchanged baseline tombstones and metadata, added and altered tombstones, removed artifact and metadata records, foreign metadata keys, legacy/current/corrupt adapter-hash evidence, corrupted disposition evidence, and a Windows subprocess that enters the real CLI and publication-preflight call path. The isolated CLI run passes `_verify_recovery_progress` and stops at the next source-binding boundary; it does not call publication, mutate production state, launch a worker, or reconstruct a date. A separate read-only call to `_verify_recovery_progress` against the live manifests, lease, checkpoint, disposition receipt, protected receipts, partial reader, and 73 pinned source files passed. Sealed archive payload revalidation remains an existing guard inside the authorized publication command. In-memory compile checks passed for the adapter and focused test file.

Read-only live-state reconciliation on 2026-10-21 at 19:51 UTC confirmed the original parent plan hash, 73 source pins and their map digest, disposition receipt digest, checkpoint generation 2 with June 21 and June 23 only, and the active single June 26 attempt. The June 26 publication intent, accounting entry, and checkpoint entry remain absent; its registered tombstone count is zero. The 19 archive records remain registered under the unchanged disposition receipt. The `BOUNDED_BATCH` permit expires at `2026-10-22T03:31:16Z`. Available space was 186.015 GiB against the current 158.028 GiB admission requirement, with the 70 GiB hard floor and 5 GiB reserve intact. These are point-in-time checks; the operator command rechecks permit expiry and capacity under the existing governance locks.

The publication-recovery command below is the next bounded operation after a separate publication-recovery authorization. It does not authorize sustained continuation. If the permit expires, capacity drops below the governed requirement, any pinned evidence changes, or the adapter reports a blocker, stop and reconcile that gate without retrying reconstruction.

```powershell
$Python = '.venv\Scripts\python.exe'
$Adapter = 'tools\workflow\historical_replay\sustain103_june26_reader_recovery_v100.py'
$RunManifest = 'artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\continuations\sustain103\run_manifest.json'
$BatchManifest = 'artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\batches\sustain103_0056\batch_manifest.json'
$ParentPlanSha256 = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
$BatchPlanSha256 = 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903'
$LeaseId = '2b50fecb297b4d40bceb468eda1d5284'
$AttemptId = '124e79d3ffdd48beb90312c70f454d54'
$DispositionPath = 'artifacts\storage_governance\3638523009\reader_recovery_dispositions\sustain103_0056_2023-06-26_124e79d3ffdd48beb90312c70f454d54.json'
$Disposition = Get-Content -LiteralPath $DispositionPath -Raw | ConvertFrom-Json
$DispositionSha256 = $Disposition.sha256
if (-not $DispositionSha256) { throw 'Disposition receipt missing; stop.' }
$RenewalPath = 'artifacts\storage_governance\3638523009\permit_renewals\sustain103_batch0056_publication_2b50fecb297b4d40bceb468eda1d5284.json'
$Renewal = Get-Content -LiteralPath $RenewalPath -Raw | ConvertFrom-Json
$RenewalSha256 = $Renewal.sha256
if (-not $RenewalSha256) { throw 'Publication-only renewal missing; stop.' }
& $Python -B $Adapter --recover-publication --authorize-publication-recovery --run $RunManifest --batch $BatchManifest --plan-sha256 $ParentPlanSha256 --batch-plan-sha256 $BatchPlanSha256 --lease $LeaseId --attempt-id $AttemptId --disposition-sha256 $DispositionSha256 --renewal $RenewalPath --renewal-sha256 $RenewalSha256
if ($LASTEXITCODE -ne 0) { throw 'Publication recovery blocked; stop and inspect the emitted evidence.' }
```

## Worker archive logical-key repair

The publication adapter's archive inventory uses physical `worker__<name>.zst` files. The original `ProductionRecoveryLifecycle.accept_production_date` builds the reader-validator map from the worker source name as `worker/<name>`, without the archive codec suffix. The adapter previously removed `.zst` from stage archives but retained it for worker archives, so the two 19-record maps differed in four keys even though every record value matched. This raised `READER_VALIDATOR_BINDING_CHANGED` before the original reader validator ran.

The adapter now removes exactly one terminal `.zst` suffix inside the `worker__` mapping branch. Stage archive normalization is unchanged. It still checks each archive's registered path, native file identity, stored hash, decoded hash, sizes, and authority. Full dictionary equality and frozen-selection equality remain required by the reader-validator wrapper. The immutable disposition receipt still verifies using its one exact accepted issuer hash above; the receipt and its content were not rewritten. The repaired adapter SHA-256 is `9679dc7e8751e7135e463a5f7917bd6a6323e4b9587bb88ff0d762b49bbb7186`.

Focused regression coverage checks all 19 logical keys against the lifecycle contract, including these four worker keys without `.zst`:

- `worker/execution_journal_v102.jsonl`
- `worker/historical_stage08_input_binding_ast_v102.json`
- `worker/progress_v102.json`
- `worker/worker_result_production_v100.json`

The isolated Windows subprocess invokes the adapter's real CLI parser and publication-authorization boundary, with only the live recovery dispatch replaced by an isolated fixture. It decompresses the 19-record fixture and reaches the unchanged `reader_validation` function. Negative cases cover duplicate keys, missing registrations or records, changed registry values, unexpected inventory names, corrupted decoded hashes, and frozen-selection mismatches. The subprocess does not call live publication, mutate production manifests, launch a worker, or reconstruct a date.

Read-only verification after the repair rechecked the immutable disposition receipt, current parent/batch/lease/attempt, checkpoint and accepted receipts, all 73 parent/batch source pins, protected evidence, and all 19 archive native identities and stored/decoded hashes. At that check, June 21 and June 23 remained the only accepted checkpoint dates at generation 2; June 26 had no publication intent, acceptance receipt, accounting entry, or checkpoint entry. The interrupted reader bytes remain sealed as `REQUIRED_ACCEPTED_EVIDENCE` with `BYTE_INTEGRITY_ONLY_NO_READER_SEMANTIC_AUTHORITY`; they are not reader output. No production state was changed by this repair or its validation.

The focused Windows suite passed 29 tests, including the full dictionary equality, rejection cases, CLI subprocess, archive decoding, and original-reader boundary. In-memory compile checks passed for the adapter and test module.

At the live recheck on `2026-10-22T02:44:38Z`, the original `BOUNDED_BATCH` permit remained valid through `2026-10-22T03:31:16Z` (46 minutes 38 seconds remaining). Available space was `201,070,510,080` bytes; the admission requirement including current reservations and the recovery control allowance was `169,682,583,786` bytes. Reader preflight capacity also passed: `704,937,984` decoded bytes required, `1,542,778,880` bytes total date allocation against a `10,737,418,240` date cap, and `187,625,472` retained bytes against a `2,147,483,648` retained cap. The existing capacity and permit checks remain in the command path. Recheck both immediately before the separately authorized publication command; if the permit has expired, obtain a separately governed renewal for the existing batch/lease. This repair does not issue or authorize renewal.

The exact publication-recovery command remains the command in the preceding section, using the original continuation and batch manifests, parent and batch plan hashes, lease, attempt, and disposition receipt SHA. It requires separate `--authorize-publication-recovery` operator authorization. **Live publication recovery and sustained continuation have not been executed.** This document does not authorize them. Do not run the command until operator authorization is separately recorded and the adapter's current-time permit and capacity gates pass.

## Follow-up: Windows reader destination path limit

The later publication-only invocation reached the original reader materializer and failed while creating `multiplier_authority_slice.jsonl` in `reader_recovery/.../generation_0001/.work/2023-06-26/reader/`. The materialized destination string was exactly 260 characters. An isolated Windows subprocess reproduced the same `FileNotFoundError: [Errno 2]` at 260 characters; a 259-character destination succeeded. The parent directory already existed, the preceding five decoded files were sealed, and the archive was present. The reader contract requires this artifact under its original logical filename, so the leaf name cannot be shortened.

New recovery generations use the compact directory component `gNNNN` (for example, `g0002`) and preflight every decoded destination against the 259-character legacy Win32 path ceiling before registering or writing outputs. Existing `generation_NNNN` directories remain recognized. The preflight now tolerates a missing filesystem entry only for an exact, empty, unbound `PENDING_NO_AUTHORITY` reader intent under this attempt's generation directory; that exception lets the existing quarantine path handle the intent. The partial live `generation_0001` is not reused or overwritten: the governed interruption flow seals its exact materialized files as byte-only evidence, cancels its empty pending destination with an immutable generation event, then selects the next generation. File-bearing mismatches, wrong paths, and altered registrations still block. This keeps archive hashes, reader semantics, attempt identity, publication gates, and Stage 02-13 behavior unchanged.

Focused validation added generation-number compatibility, the 260/259 path boundary, missing required archive-set rejection, overlong-root rejection before writes, wrong-destination rejection, exact empty-intent preflight, interrupted-generation quarantine idempotence, and compact generation-event verification. A Windows subprocess exercised the adapter CLI parser, the unchanged reader validator, and the original `GovernedRecoveryLifecycle.decode_verified_record` method against isolated compressed archives with initially missing reader directories. Publication was not called, and no reconstruction ran. The sustain103 reader-recovery suite passed 36 tests; compile checks passed.

At the latest read-only recheck on `2026-10-22`, `_verify_recovery_progress` passed with the narrowly validated empty-generation-intent exception. The parent, batch, lease, and June 26 attempt remained `RUNNING`, attempt count 1; checkpoint generation 2 still contained only June 21 and June 23. The immutable disposition receipt remained valid. All 19 archive files remained present with their sealed file identities and stored sizes; the immediately preceding blocked invocation had passed the adapter's full stored/decoded archive verification before entering reader materialization. The failed reader generation contains five `SEALED_EXACT` temporary decoded files and one absent `PENDING_NO_AUTHORITY` destination. No June 26 publication intent, accounting, or checkpoint record exists. No live controller or worker process matched the registered owner identities.

The permit is bound to batch 0056 with scope `BOUNDED_BATCH` and expires at `2026-10-22T03:31:16Z`; capacity passed at the latest check (`200,685,600,768` free bytes against `169,489,047,786` required including reservations and control allowance). That check reported 149 seconds remaining; a UTC clock read moments later showed about 134 seconds to expiry. Treat the permit as imminently expiring: rerun the operator admission preflight immediately before any separately authorized publication recovery. If the permit has expired, stop and obtain a governed renewal for the existing batch and lease. The publication command in the ordered procedure remains the only live recovery entry point; it will quarantine `generation_0001` and select a short-path generation after all existing permit, capacity, ownership, archive, source-binding, and disposition checks pass. **No disposition, publication recovery, or continuation has been executed.**

## Current batch 0056 sustained-renewal commands

Run each block from the repository root in a fresh PowerShell session. Step 1 requires separate authorization to issue a sustained-processing renewal. It writes the new immutable sidecar and standard terminal result files; it does not start production. The operator identity is prompted and validated before Python is invoked. The CLI result and sidecar are checked for exact scope, dates, and authority flags.

```powershell
$ErrorActionPreference = 'Stop'
$Python = '.venv\Scripts\python.exe'
$RenewalAdapter = 'tools\workflow\historical_replay\sustain103_batch0056_sustained_permit_renewal_v100.py'
$ParentPlanSha256 = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
$BatchPlanSha256 = 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903'
$LeaseId = '2b50fecb297b4d40bceb468eda1d5284'
$RenewalPath = 'artifacts\storage_governance\3638523009\permit_renewals\sustain103_batch0056_sustained_2b50fecb297b4d40bceb468eda1d5284.json'
foreach ($RequiredPath in @($Python, $RenewalAdapter)) { if (-not (Test-Path -LiteralPath $RequiredPath -PathType Leaf)) { throw "Required file missing: $RequiredPath" } }
if ([string]::IsNullOrWhiteSpace($ParentPlanSha256) -or [string]::IsNullOrWhiteSpace($BatchPlanSha256) -or [string]::IsNullOrWhiteSpace($LeaseId)) { throw 'Pinned authorization binding is missing; stop before argparse.' }
$OperatorIdentity = Read-Host 'Operator identity authorizing batch 0056 sustained-permit renewal'
if ([string]::IsNullOrWhiteSpace($OperatorIdentity)) { throw 'Operator identity is required; no command was run.' }
if (Test-Path -LiteralPath $RenewalPath -PathType Leaf) { $PriorEnvelope = Get-Content -LiteralPath $RenewalPath -Raw | ConvertFrom-Json; $ExpiresEpoch = [long]$PriorEnvelope.renewal.renewed_expires_epoch } else { $ExpiresEpoch = [DateTimeOffset]::UtcNow.AddDays(30).ToUnixTimeSeconds() }
$IssueLines = & $Python -B $RenewalAdapter --issue-renewal --authorize-renewal --authorized-by $OperatorIdentity --expires-epoch $ExpiresEpoch --parent-plan-sha256 $ParentPlanSha256 --batch-plan-sha256 $BatchPlanSha256 --lease $LeaseId
$IssueExit = $LASTEXITCODE
$IssueText = $IssueLines -join [Environment]::NewLine
if ($IssueExit -ne 0) { throw "Renewal issuance blocked (exit $IssueExit); inspect terminal_output and stop." }
$Issue = $IssueText | ConvertFrom-Json
if ($Issue.decision -notin @('SUSTAIN103_BATCH0056_SUSTAINED_RENEWAL_ISSUED','SUSTAIN103_BATCH0056_SUSTAINED_RENEWAL_REUSED') -or $Issue.scope -ne 'SUSTAINED_BATCH_CONTINUATION' -or $Issue.publication_recovery_authorized -ne $false -or $Issue.sustained_production_authorized -ne $true -or (@($Issue.authorized_dates) -join ',') -ne '2023-06-27,2023-06-28,2023-06-29,2023-06-30,2023-07-03') { throw 'Renewal result has an unexpected scope or date set; stop.' }
if (-not (Test-Path -LiteralPath $RenewalPath -PathType Leaf)) { throw 'Expected immutable renewal sidecar is missing; stop.' }
$Envelope = Get-Content -LiteralPath $RenewalPath -Raw | ConvertFrom-Json
if ($Envelope.sha256 -ne $Issue.renewal_sha256 -or $Envelope.renewal.sustained_production_authorized -ne $true -or $Envelope.renewal.publication_recovery_authorized -ne $false -or [long]$Envelope.renewal.renewed_expires_epoch -le [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()) { throw 'Renewal sidecar integrity, authority, or expiry check failed; stop.' }
Write-Output "Verified $($Issue.decision): $($Issue.renewal_sha256)"
```

Expected Step 1 result: exit code 0 and decision `SUSTAIN103_BATCH0056_SUSTAINED_RENEWAL_ISSUED` (or the identical `..._REUSED` result for an idempotent repeat with the same operator identity and expiry). In the renewal, `publication_recovery_authorized` is false and `sustained_production_authorized` is true; only the five dates above are authorized. Stop on any other output; do not edit or replace the sidecar.

Step 2 requires separate sustained-continuation authorization. It invokes the original v103 controller through the bounded adapter and can mutate production state, execute the five remaining dates, and then proceed through standard v103 admission for subsequent batches. Each later batch must receive its own normal governed permit; this renewal ends with batch 0056. The prompted operator identity is validated before invocation; the adapter's explicit `--authorize-sustained` flag is the enforced continuation gate.

```powershell
$ErrorActionPreference = 'Stop'
$Python = '.venv\Scripts\python.exe'
$RenewalAdapter = 'tools\workflow\historical_replay\sustain103_batch0056_sustained_permit_renewal_v100.py'
$RunManifest = 'artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\continuations\sustain103\run_manifest.json'
$BatchManifest = 'artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\batches\sustain103_0056\batch_manifest.json'
$ParentPlanSha256 = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
$BatchPlanSha256 = 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903'
$LeaseId = '2b50fecb297b4d40bceb468eda1d5284'
$RenewalPath = 'artifacts\storage_governance\3638523009\permit_renewals\sustain103_batch0056_sustained_2b50fecb297b4d40bceb468eda1d5284.json'
foreach ($RequiredPath in @($Python, $RenewalAdapter, $RunManifest, $BatchManifest, $RenewalPath)) { if (-not (Test-Path -LiteralPath $RequiredPath -PathType Leaf)) { throw "Required file missing: $RequiredPath" } }
if ([string]::IsNullOrWhiteSpace($ParentPlanSha256) -or [string]::IsNullOrWhiteSpace($BatchPlanSha256) -or [string]::IsNullOrWhiteSpace($LeaseId)) { throw 'Pinned authorization binding is missing; stop before argparse.' }
$RenewalEnvelope = Get-Content -LiteralPath $RenewalPath -Raw | ConvertFrom-Json
$ExpectedRenewalSha256 = $RenewalEnvelope.sha256
if ($ExpectedRenewalSha256 -notmatch '^[0-9a-fA-F]{64}$' -or $RenewalEnvelope.renewal.scope -ne 'SUSTAINED_BATCH_CONTINUATION' -or $RenewalEnvelope.renewal.sustained_production_authorized -ne $true -or $RenewalEnvelope.renewal.publication_recovery_authorized -ne $false -or (@($RenewalEnvelope.renewal.authorized_dates) -join ',') -ne '2023-06-27,2023-06-28,2023-06-29,2023-06-30,2023-07-03' -or [long]$RenewalEnvelope.renewal.renewed_expires_epoch -le [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()) { throw 'Renewal sidecar binding, authority, date, or expiry check failed; stop.' }
$ContinuationOperatorIdentity = Read-Host 'Operator identity separately authorizing sustained continuation'
if ([string]::IsNullOrWhiteSpace($ContinuationOperatorIdentity)) { throw 'Continuation operator identity is required; no command was run.' }
Write-Output "Separate sustained-continuation authorization supplied by $ContinuationOperatorIdentity; invoking original v103 continuation."
$ResumeLines = & $Python -B $RenewalAdapter --resume-renewed --authorize-sustained --run $RunManifest --plan-sha256 $ParentPlanSha256 --batch-plan-sha256 $BatchPlanSha256 --batch $BatchManifest --lease $LeaseId --renewal $RenewalPath --renewal-sha256 $ExpectedRenewalSha256
$ResumeExit = $LASTEXITCODE
$ResumeText = $ResumeLines -join [Environment]::NewLine
if ($ResumeText) { Write-Output $ResumeText }
if ($ResumeExit -ne 0) { throw "Sustained continuation blocked or failed (exit $ResumeExit); inspect terminal_output and reconcile before any retry." }
```

Expected Step 2 boundary: exit code 0 with the original v103 terminal JSON and June 27 admitted first under the pinned batch-0056 renewal. Previously accepted dates must remain accepted and must not be reconstructed. When batch 0056 closes, later batches use standard v103 admission and their own permits; this renewal must not authorize another batch or date. A nonzero exit is not permission to retry: inspect durable state and use only the governed recovery path for the reported boundary.

Neither command was executed as part of source integration. The continuation command is provided only for use after separately approved renewal issuance and continuation authorization, with current capacity, ownership, and immutable bindings revalidated.

## Batch 0056 renewed-worker interpreter failure

This section supersedes the earlier Step 1/Step 2 batch-0056 commands for the current live state. Do not run either command while the parent, batch, lease, and June 27 attempt are `FAILED_BLOCKED`.

The later June 27 attempt failed before reconstruction because the renewed-worker launcher selected `sys._base_executable`. In this checkout the controller runs from `.venv\Scripts\python.exe`, where `zstandard 0.25.0` is installed; the base Python 3.14 executable does not have that dependency. The durable stop record `stop_2b50fecb_1457c367.json` records `RENEWED_WORKER_FAILED:2` and the child's `ModuleNotFoundError: No module named 'zstandard'`.

The launcher now uses the controller's `sys.executable`, verifies any explicit worker-interpreter override resolves to that same executable, and starts the child with direct `subprocess.Popen` using the existing adapter entry point. This matches v103's `fresh_worker` process-launch contract and preserves the registered controller/worker PID and process-start identity checks. It does not change lease, permit, capacity, attempt, or retry validation. The Windows subprocess tests verify the venv imports `zstandard`, exercise the worker-parent identity check, and preserve the base-interpreter failure as `RENEWED_WORKER_FAILED`.

The failed attempt is not eligible for normal continuation: June 27 attempt `b6d0a70da88a4888903ee5d6734b9158` is recorded `FAILED_BLOCKED` at attempt count 1 (`max_attempts=1`, `retry_dates=[]`), and a worker identity was registered even though no scratch, date artifacts, publication, accounting, or checkpoint entry exists. The parent, batch 0056, and lease are `FAILED_BLOCKED`; no registered process identity is currently live. Do not treat the absent output files as an unused attempt or retry it. A governed disposition specific to this worker-registered pre-reconstruction failure is required before continuation can be considered.

The immutable sustained-renewal sidecar remains preserved and expires at `2026-11-21T06:44:19Z`, but its `issuer_sha256` is `045f342611cda4bf331ccc8a02101b3033d020bf753c8fa2bd8d04e09bd73aca`, not the corrected adapter SHA. It therefore cannot authorize the corrected launcher. Do not overwrite or reuse it. After a separately governed disposition, issuance must use a governed successor renewal bound to the corrected adapter and current lease/checkpoint/source bindings; renewal issuance and sustained continuation still require separate operator authorization. The original BOUNDED_BATCH permit expired at `2026-10-22T03:31:16Z`.

Final read-only checks on `2026-10-22` confirmed June 26 remains `COMPLETE_ACCEPTED` at checkpoint generation 3, with receipt `ec5e2b2216b300bbde3203c652eba2e7b3d90cfc2547251134fcbd3f346e657a` matching the physical acceptance receipt. The checkpoint still contains only June 21, June 23, and June 26. All 73 source files verified against binding digest `ff268c60785520caf0ad1089590ff6c593a50ccfb4bf7eb7e8a44edab85ff457`. Capacity check passed (`201,148,813,312` free bytes; `170,199,465,725` required; hard floor `75,161,927,680` bytes plus reserve and margin). These checks do not clear the failed-state or expired original-permit gates. **No disposition, renewal, continuation, or reconstruction was executed.**

## Sustained-renewal issuance snapshot correction

The first live issuance attempt stopped before sidecar creation with `TypeError: _live_context() got an unexpected keyword argument 'state'`. `_issue_live` already holds the original v103 single-operator guard and the storage-governance transaction lock, then passes that transaction's verified state snapshot into `_live_context`. The adapter now forwards its optional `state` argument to the June 26 recovery adapter's `_context(state=...)`; that reader uses the supplied snapshot rather than reopening admission state outside the lock. Permit, capacity, lease, source-pin, checkpoint, receipt, owner, and retirement-aware governance checks remain in the same guarded issuance path.

Focused tests exercise successful issuance and existing-sidecar reuse through `_issue_live`, transaction-snapshot identity, wrong plan/lease, conflicting operator/expiry, corrupt existing sidecar, and interruption while loading the transaction snapshot. A Windows PowerShell subprocess reaches the actual issuance CLI argument-binding boundary using an isolated script root. The 20-test sustained-renewal suite passes; the existing storage-governance state, original permit, publication-only renewal, manifests, accepted receipts, and checkpoint are not changed by the repair or tests.

## June 27 disposition eligibility reconciliation

This section supersedes any earlier implication that the existing unstarted-attempt disposition can be applied to June 27. Source order is: the worker validates its admitted batch, constructs governance, calls `attach_worker`, then constructs `DateOwnedScratchRecoveryLifecycle`; its base constructor calls `load_bound` for `lossless_full_chain_storage_v100.py`, whose module import requires `zstandard`. The import fails before the worker calls `reconstruct_once`; the attempt directory is created only later inside `reconstruct_once`. The durable June 27 lease confirms one registered worker identity but no June 27 artifact registrations, work/attempt directory, publication directory or intent, accounting, or checkpoint entry. No historical reconstruction or governed date output was created, but the worker-registration side effect was durable and is preserved in the failed lease and stop evidence.

The existing unstarted-attempt disposition requires an empty worker registry and is not applicable. Standard v103 resume requires a sealed worker result marker for an active date. Without that marker it blocks; clearing the date and calling `reserve_date` also blocks because the existing attempt count is 1, the maximum is 1, and `retry_dates` is empty. No existing contract supports re-registering a worker under this already reserved attempt. The attempt identity and count must not be reset, and this guide authorizes no substitute worker launch. **Decision: BLOCKED pending a separately approved contract that explicitly decides whether same-reservation worker re-entry is allowed and preserves the original worker registration, failure, stop record, attempt identity, and count.** There are no validated disposition, successor-renewal, or continuation commands for the present state; do not run the earlier command blocks.
