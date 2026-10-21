# sustain103 June 26 reader-validation recovery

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

The original batch 0056 `BOUNDED_BATCH` permit is pinned to this batch and has `max_attempts=1` with no retry dates. Its expiry must be checked before each mutating command. Current evidence recorded expiry at `2026-10-22T03:31:16Z`; if it has expired by execution time, stop and obtain a separately governed authorization for this same lease. Do not substitute a batch 0054 renewal or bypass expiry validation. Capacity, source-binding, ownership, storage-floor, and permit checks run again inside the adapter and controller.

## Retirement-aware governance reader

The failed disposition invocation stopped while constructing the storage-governance reader, before it entered the June 26 disposition. The admission state contains one immutable failed-retirement reference for the separate run `capacity_capped_v100_qualified_002`. The generic v100 reader deliberately rejects any state containing such references with `FAILED_RETIREMENT_READER_UPGRADE_REQUIRED`.

The existing v103 continuation binds `DispositionVolumeGovernance`, which validates retirement receipt identity, digest, policy, and immutable failed-lease contents while denying operations on retired leases. The June 26 adapter now uses that same v103-bound governance factory and batch controller. It checks the active batch permit's `failed_lease_disposition_sha256` and `failed_lease_guard_amendment_sha256` against the existing v103 bindings. The retired lease and receipt are not changed, removed, or used to authorize June 26.

If the referenced retirement receipt is missing, corrupt, or no longer matches its original failed lease, the v103 reader remains fail-closed. The observed blocker did not change the parent, batch, active lease, attempt, checkpoint, accepted receipts, or June 26 outputs; the adapter only reported the failure in terminal output.

## Recovery behavior

The adapter at `tools/workflow/historical_replay/sustain103_june26_reader_recovery_v100.py` is pinned to the identities above. Before disposition it checks the failed manifests, lease and attempt, stop record, checkpoint and earlier receipts, source pins, worker result, partial reader file, and archive inventory. Before reuse it validates each sealed archive's native file identity and stored hash, then checks its decoded byte count and raw hash.

Disposition preserves the partial reader at its original path. After separate publication authorization, the adapter seals its exact bytes and marks them as evidence with `BYTE_INTEGRITY_ONLY_NO_READER_SEMANTIC_AUTHORITY`. It then materializes verified inputs under a new, attempt-specific `reader_recovery` generation. Interrupted generations are preserved with immutable evidence or reused only when all output hashes, native identities, and archive keeper bindings match. Unknown or altered files stop recovery.

The unchanged `reader_validation` function is run against those separate files. It checks JSON/JSONL decoding, construction-to-retained-row source coverage, and the Stage 13 retained count. No Stage 14 calculation or orchestrator runs. The existing `ProductionRecoveryLifecycle.accept_production_date`, metadata publication, atomic bundle publisher, checkpoint, accounting, cleanup, and batch acceptance routines own publication. A failed or interrupted operation must be rerun only through this same governed recovery command after inspecting its durable state; do not manually edit a manifest, lease, checkpoint, receipt, permit, or file.

## Ordered operator procedure

Run PowerShell from the repository root. First inspect current state, free capacity, and the original permit expiry. Stop if the parent, child, lease, attempt, source pins, checkpoint, receipts, partial-reader file, worker result, or archive identities differ from the pinned specification; if a controller or worker owns the lease; if the permit is expired; or if capacity checks fail.

### 1. Failed-state disposition

This command mutates the immutable disposition receipt, lease state, batch manifest, and parent manifest. It does not change the checkpoint or acceptance receipts.

```powershell
$Python = '.venv\Scripts\python.exe'
$Adapter = 'tools\workflow\historical_replay\sustain103_june26_reader_recovery_v100.py'
$RunManifest = 'artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\continuations\sustain103\run_manifest.json'
$BatchManifest = 'artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\batches\sustain103_0056\batch_manifest.json'
$ParentPlanSha256 = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
$BatchPlanSha256 = 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7815010740e93abd442903'
$FailedParentSha256 = '15e2688ad609d52120686f19ebd3a449d9a32810922893ce174b4462d1a28e3b'
$LeaseId = '2b50fecb297b4d40bceb468eda1d5284'
$AttemptId = '124e79d3ffdd48beb90312c70f454d54'
$OperatorIdentity = Read-Host 'Operator identity authorizing failed-state disposition'
& $Python -B $Adapter --apply-disposition --authorize-reader-disposition --authorized-by $OperatorIdentity --run $RunManifest --batch $BatchManifest --plan-sha256 $ParentPlanSha256 --batch-plan-sha256 $BatchPlanSha256 --failed-parent-sha256 $FailedParentSha256 --lease $LeaseId --attempt-id $AttemptId
if ($LASTEXITCODE -ne 0) { throw 'Disposition blocked; stop and inspect the emitted evidence.' }
```

Expected decision: `SUSTAIN103_JUNE26_READER_FAILURE_DISPOSITIONED`, with attempt count 1 and both publication and sustained-production authorization false. Stop on any other decision.

### 2. Reconcile publication from existing outputs

This command mutates storage-governance state for the preserved reader bytes and new reader generation, writes the normal acceptance receipt and publication intent, publishes the existing archives, updates accounting and checkpoint generation, cleans only eligible governed scratch, and records June 26 acceptance in the batch manifest. It never launches a worker or reconstructs Stage 02-13.

```powershell
$DispositionPath = 'artifacts\storage_governance\3638523009\reader_recovery_dispositions\sustain103_0056_2023-06-26_124e79d3ffdd48beb90312c70f454d54.json'
$Disposition = Get-Content -LiteralPath $DispositionPath -Raw | ConvertFrom-Json
$DispositionSha256 = $Disposition.sha256
if (-not $DispositionSha256) { throw 'Disposition receipt missing; stop.' }
& $Python -B $Adapter --recover-publication --authorize-publication-recovery --run $RunManifest --batch $BatchManifest --plan-sha256 $ParentPlanSha256 --batch-plan-sha256 $BatchPlanSha256 --lease $LeaseId --attempt-id $AttemptId --disposition-sha256 $DispositionSha256
if ($LASTEXITCODE -ne 0) { throw 'Publication recovery blocked; stop and inspect the emitted evidence.' }
```

Expected decision: `SUSTAIN103_JUNE26_PUBLISHED_FROM_SEALED_OUTPUTS`. Verify that the returned acceptance receipt is referenced by checkpoint generation 3, volume accounting, and the batch manifest; June 21 and June 23 remain unchanged. Stop if a reconstruction/worker marker appears, any receipt or source binding differs, or the checkpoint is not exactly the expected next generation.

### 3. Resume the original sustained continuation

This is a separate production authorization. It uses the original v103 controller and the original continuation plan. It does not use a renewal sidecar. It may reconstruct future, not-yet-accepted dates under the existing governed permits.

```powershell
& $Python -B 'tools\workflow\historical_replay\continuous_production_recovery_v103.py' --execute --run $RunManifest --plan-sha256 $ParentPlanSha256 --resume --authorize-sustained
if ($LASTEXITCODE -ne 0) { throw 'Sustained continuation blocked; stop and inspect the emitted evidence.' }
```

If the batch permit has expired, or the first two commands do not report the expected decision and invariants, do not run this command. Any additional disposition, permit issuance/renewal, retry, or recovery adapter requires its own governed review and authorization.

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
& $Python -B $Adapter --recover-publication --authorize-publication-recovery --run $RunManifest --batch $BatchManifest --plan-sha256 $ParentPlanSha256 --batch-plan-sha256 $BatchPlanSha256 --lease $LeaseId --attempt-id $AttemptId --disposition-sha256 $DispositionSha256
if ($LASTEXITCODE -ne 0) { throw 'Publication recovery blocked; stop and inspect the emitted evidence.' }
```
