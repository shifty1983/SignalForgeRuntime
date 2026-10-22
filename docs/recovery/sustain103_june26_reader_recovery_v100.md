# sustain103 June 26 reader-validation recovery

> **Current state update (read-only, 2026-10-22): June 26 recovery succeeded.** The date is `COMPLETE_ACCEPTED` and `PUBLISHED`; acceptance receipt `ec5e2b2216b300bbde3203c652eba2e7b3d90cfc2547251134fcbd3f346e657a` is recorded in checkpoint generation 3, publication, and accounting. Historical reconstruction was not run and no worker was launched for this publication recovery. The original parent plan and accepted dates remain unchanged.

The parent and batch 0056 remain `RUNNING`; the lease is `BETWEEN_DATES` with no active date. The next selected date is **2023-06-27**. The five remaining dates in this batch are 2023-06-27, 2023-06-28, 2023-06-29, 2023-06-30, and 2023-07-03. Attempt count remains 1 for June 26; each remaining date is limited to one attempt with no retries.

The original `BOUNDED_BATCH` permit expired at `2026-10-22T03:31:16Z`. The issued batch-0056 publication sidecar is only `PUBLICATION_RECOVERY_ONLY` for June 26; it cannot authorize any remaining date. The batch-0054 renewal is bound to a different lease. The separate sustained renewal described below has not been issued. The registered controller PID is stale (no matching process identity); there are no registered worker PIDs. Capacity passed at the latest read-only check with the 70 GiB hard floor, 5 GiB reserve, 1 GiB margin, and storage control allowance included. Recheck capacity and ownership when issuing and resuming.

**Do not execute the historical disposition, publication-recovery, publication-renewal, or generic resume commands reproduced below.** Those gates are already closed or their authority is inapplicable. Use only the batch-0056 sustained-renewal and `--resume-renewed` sequence under separate operator authorization. This adapter's expiry relief ends at batch 0056; the original v103 controller obtains a separate normal permit for each subsequent batch.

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

Separate operator approvals are required for disposition, publication recovery, publication-only permit renewal, sustained permit renewal, and sustained continuation:

1. `--authorize-reader-disposition` authorizes only the failed-state disposition. It writes an immutable disposition receipt and restores the existing parent, child, and lease control states while preserving the original attempt ID and count. It does not authorize publication, a retry, or sustained production.
2. `--authorize-publication-recovery` authorizes reuse of the existing worker output and sealed archives through the original reader validator and publisher. It can reclassify the partial reader bytes as byte-integrity evidence, create a separate reader generation, publish the accepted bundle, account for it, advance the checkpoint, and finalize the batch date. It cannot launch a worker or reconstruct a date.
3. `--authorize-renewal` on the batch-0056 publication renewal adapter authorized only publication. That gate is already closed and its sidecar cannot authorize production.
4. `--authorize-renewal` on `sustain103_batch0056_sustained_permit_renewal_v100.py` authorizes an immutable sustained-processing sidecar for only June 27, 28, 29, 30, and July 3 within this exact batch and lease.
5. `--authorize-sustained` on the same adapter separately authorizes the continuation command. The sidecar does not alter the original permit. Once batch 0056 closes, v103 creates the next batch through ordinary governed admission and its own permit; the batch-0056 expiry guard does not apply to it.

The original batch 0056 `BOUNDED_BATCH` permit is pinned to this batch and has `max_attempts=1` with no retry dates. It expired at `2026-10-22T03:31:16Z`. The batch 0054 sidecar is bound to another lease and cannot authorize this batch. The publication-only batch 0056 renewal was issued and remains publication scoped; the separate sustained renewal below is required for the remaining batch dates. Capacity, source-binding, ownership, storage-floor, and expiry checks run again before renewal and continuation.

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

**This publication-only issuance command is historical and has already been executed. Do not rerun it.** Its resulting sidecar is valid only for June 26, which is already accepted.

## Batch 0056 sustained-processing renewal (next authorization gate)

No general active-batch renewal applies here: the existing sustained renewal adapter is pinned to batch 0054, and the batch-0056 sidecar above is publication-only. This bounded adapter issues one immutable sidecar for the exact five remaining selected dates in batch 0056. It binds the original parent and batch plans, lease and permit, all 73 source pins, checkpoint generation 3 and receipts, attempt policy, capacity, controller/recovery code, and expiry. It does not update the original permit or authorize publication, retries, previously accepted dates, or any later batch.

The first command writes only the new immutable sustained-renewal sidecar and the three shared terminal files. It requires separate permit-renewal authorization. Its expiry is set to 30 days (the adapter maximum); the command rechecks current state, owner, source bindings, permit, and capacity. The sidecar path is `artifacts\storage_governance\3638523009\permit_renewals\sustain103_batch0056_sustained_2b50fecb297b4d40bceb468eda1d5284.json`.

```powershell
$Python = '.venv\Scripts\python.exe'
$RenewalAdapter = 'tools\workflow\historical_replay\sustain103_batch0056_sustained_permit_renewal_v100.py'
$ParentPlanSha256 = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
$BatchPlanSha256 = 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7810740e93abd442903'
$LeaseId = '2b50fecb297b4d40bceb468eda1d5284'
$ExpiresEpoch = [DateTimeOffset]::UtcNow.AddDays(30).ToUnixTimeSeconds()
$OperatorIdentity = Read-Host 'Operator identity authorizing batch 0056 sustained-permit renewal'
& $Python -B $RenewalAdapter --issue-renewal --authorize-renewal --authorized-by $OperatorIdentity --expires-epoch $ExpiresEpoch --parent-plan-sha256 $ParentPlanSha256 --batch-plan-sha256 $BatchPlanSha256 --lease $LeaseId
if ($LASTEXITCODE -ne 0) { throw 'Sustained renewal blocked; stop and inspect emitted evidence.' }
```

Verify the issued decision is `SUSTAIN103_BATCH0056_SUSTAINED_RENEWAL_ISSUED`, `scope` is `SUSTAINED_BATCH_CONTINUATION`, `authorized_dates` is exactly June 27, 28, 29, 30, and July 3, `publication_recovery_authorized` is false, and `sustained_production_authorized` is true. Then obtain separate sustained-continuation authorization before the following command. It invokes the original v103 controller. It may process only the five remaining dates of batch 0056 under the exact lease. After that batch closes, v103's normal batch admission issues independent permits and leases for later batches; this adapter passes those batches to the original worker and never extends batch 0056 authority across the boundary.

```powershell
$Python = '.venv\Scripts\python.exe'
$RenewalAdapter = 'tools\workflow\historical_replay\sustain103_batch0056_sustained_permit_renewal_v100.py'
$RunManifest = 'artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\continuations\sustain103\run_manifest.json'
$BatchManifest = 'artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\batches\sustain103_0056\batch_manifest.json'
$ParentPlanSha256 = 'b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c'
$BatchPlanSha256 = 'a63169aac14ecf4146b7ed6ba2079681d89d652a8b7810740e93abd442903'
$LeaseId = '2b50fecb297b4d40bceb468eda1d5284'
$RenewalPath = 'artifacts\storage_governance\3638523009\permit_renewals\sustain103_batch0056_sustained_2b50fecb297b4d40bceb468eda1d5284.json'
$Renewal = Get-Content -LiteralPath $RenewalPath -Raw | ConvertFrom-Json
$RenewalSha256 = $Renewal.sha256
if (-not $RenewalSha256) { throw 'Sustained renewal missing; stop.' }
& $Python -B $RenewalAdapter --resume-renewed --authorize-sustained --run $RunManifest --plan-sha256 $ParentPlanSha256 --batch-plan-sha256 $BatchPlanSha256 --batch $BatchManifest --lease $LeaseId --renewal $RenewalPath --renewal-sha256 $RenewalSha256
if ($LASTEXITCODE -ne 0) { throw 'Sustained continuation blocked; stop and inspect emitted evidence.' }
```

This continuation command mutates production state and executes future historical dates; it is **not executed by this task**. Stop if the permit or renewal expires, capacity/ownership changes, accepted evidence differs, batch 0056 does not match the pinned manifest, or v103 reports a blocker. Do not rerun June 26 or change `max_attempts=1`/empty `retry_dates`.

> **Historical recovery record:** Sections below retain the earlier June 26 failure diagnosis and commands for audit context. Their old status statements and commands are superseded by the current state update and the batch-0056 sustained-processing sequence above. June 26 publication has succeeded; this work has not issued the sustained renewal or continued production.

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
