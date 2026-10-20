# sustain103 renewed worker batch path and parent recovery v100

Implementation and isolated validation only. No live disposition, renewal,
continuation, reconstruction, Stage 14 or performance processing was executed.
The shared terminal files and workflow/current records retain their prior bytes.

## Scope and immutable bindings

- Continuation: sustain103; batch: sustain103_0054.
- Lease: a8375546b0cb4b1ba570b099c33abd65.
- Admission-record attempt: 6ff62533e42e4e4e8cc9135ff44caba2 (32 characters).
- Parent plan: b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c.
- Exact failed parent envelope digest: 008373cab5c7c349556d5be0e412d2bd68e333445a7a83a3c3e3a756f44c8574.
- Current batch digest: c8f7a0113176e1f34b895d0732eefed63f09023745390de4cecd3c3af46e7f82.
- Current lease digest: cd984000c1a0abb1022a0c48f56c352c33d2cbeddb573e170c94dbb5bfcdc2ed.
- Existing May 31 disposition envelope: d48e086a5edf4b9861e722e5e42a2d0c3078b106defa7d1c96ee65d5463ae578.
- Original stop file: cecae9c4b44f0dcff41c4a4b948bcf7be6f8a729046eb03b91c297f7238630ee.
- May 30 checkpoint generation: 2; receipt: 377348d3fa1682cbf832fd7030378a8d9fdd05283dd065f51273f5b86f1e4e9e.
- Existing renewal envelope: 58a34daebd8dbe49dd8ece6c4ec46720ea37d8065d889a01acf76e1894e1d595.
- Existing renewal expiry: epoch 1793641948; 2026-11-02 17:52:28 UTC,
  November 2, 2026 at 9:52:28 AM Pacific. Its existing authorizer is 02011715.

The shorter attempt string from earlier handoffs is rejected. All commands here
use the actual admission-record identity. No historical plan or lease is replaced.

## Repair and recovery protocol

The renewal adapter validates the batch path against the original canonical batch
manifest before ownership reconciliation, launch, and worker dispatch. The child
command now carries --batch and forwards it to the unchanged v103 batch parser.
An explicit wrong path or missing worker path fails before ownership or worker
registration. The original resume invocation may omit --batch: its default is
the fixed, validated original batch path. Commands below include it explicitly.

The new sustain103_worker_path_parent_disposition_v100 adapter restores only the
exact failed parent. It leaves the batch, lease, owner, attempt count, max_attempts=1,
retry_dates=[], permit, checkpoint, accounting and accepted outputs unchanged.
It neither grants a new attempt nor starts a worker.

The adapter takes the existing continuation operator lock, then holds the volume
governance transaction through proof and parent promotion. It requires the recorded
owner to be absent, no workers, no May 31 artifacts or directory claims, no scratch
date root, no accepted date root, no publication, no accounting, no completed date,
and no checkpoint entry. It checks all original plan/permit bindings, both sets of
73 physical source pins, the original disposition and stop evidence, and May 30's
physical acceptance receipt. It verifies the existing renewal, including expiry,
against the proposed parent RUNNING state. All current capacity reservations,
the 70 GiB hard floor and the existing reserve remain in the admission calculation;
an additional 2 MiB control allowance is required for each disposition operation.

Before any parent change, the adapter flushes and immutably publishes a new receipt
under storage_governance/3638523009/failed_continuation_dispositions:

    sustain103_parent_batch_path_008373cab5c7.json

The receipt preserves the full failed parent, current batch and lease/owner,
checkpoint, prior disposition (including its earlier failure), original stop,
current terminal failure output, protected hashes, authorization and adapter hashes.
The original receipt and stop record are never overwritten. A unique flushed
parent staging envelope is checked and promoted using the existing native durable
replacement primitive. Only phase, blockers and one new recovery-history reference
change in the parent. Incomplete pending/staging files are retained. More than
eight pending files for an operation requires review rather than cleanup.

The same separately authorized command resumes an interruption before/after receipt
publication, parent staging or parent replacement. It accepts only the original
failed parent or its exact receipt-bound target. It rechecks sources, dead ownership,
output absence, permit/renewal expiry, capacity and all protected evidence on every
retry. A later production change, new failure, active/reused PID, output, altered
evidence or conflicting authorizer fails closed. Repetition before production
advances preserves the receipt, parent bytes, lease and checkpoint.

## Separately authorized operator steps

Each numbered step requires its own explicit operator authorization. Execute and
review one step at a time. Close, document and accept the parent disposition gate
before advancing. These commands are supplied for operator review and were not run.

### 1. Authorize and apply the exact parent disposition

This step creates immutable evidence and changes only the parent control manifest.

```powershell
Set-Location 'C:\Users\02011715\Documents\SignalForgeRuntime'

& .\.venv\Scripts\python.exe -B `
  .\tools\workflow\historical_replay\sustain103_worker_path_parent_disposition_v100.py `
  --apply `
  --authorize-parent-disposition `
  --authorized-by 02011715 `
  --parent-plan-sha256 b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c `
  --lease a8375546b0cb4b1ba570b099c33abd65 `
  --attempt-id 6ff62533e42e4e4e8cc9135ff44caba2 `
  --failed-parent-sha256 008373cab5c7c349556d5be0e412d2bd68e333445a7a83a3c3e3a756f44c8574

if ($LASTEXITCODE -ne 0) { throw 'Parent disposition did not complete.' }
```

Review the new receipt and unchanged child/lease/checkpoint evidence. A different
live state or expired renewal requires review; do not reuse the older disposition.

### 2. Separately authorize validation and reuse of the existing renewal

The supported --issue-renewal interface revalidates and returns the existing
sidecar when present and valid, with the same authorizer. It preserves the original
expiry; --expires-epoch is required by the CLI and does not extend the existing
record. It writes the shared terminal outputs. The presence/hash guards below
prevent intentionally requesting a replacement through this procedure.

```powershell
Set-Location 'C:\Users\02011715\Documents\SignalForgeRuntime'
$renewalPath = 'C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\storage_governance\3638523009\permit_renewals\sustain103_a8375546b0cb4b1ba570b099c33abd65.json'
$expectedRenewalSha = '58a34daebd8dbe49dd8ece6c4ec46720ea37d8065d889a01acf76e1894e1d595'
if (-not (Test-Path -LiteralPath $renewalPath -PathType Leaf)) { throw 'Original renewal sidecar is missing.' }
$existingRenewal = Get-Content -LiteralPath $renewalPath -Raw | ConvertFrom-Json
if ($existingRenewal.sha256 -ne $expectedRenewalSha) { throw 'Original renewal hash differs.' }

$renewalOutput = & .\.venv\Scripts\python.exe -B `
  .\tools\workflow\historical_replay\renew_sustained_active_lease_permit_v100.py `
  --issue-renewal `
  --authorize-renewal `
  --authorized-by 02011715 `
  --expires-epoch 1793641948 `
  --parent-plan-sha256 b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c `
  --lease a8375546b0cb4b1ba570b099c33abd65

if ($LASTEXITCODE -ne 0) { throw 'Existing renewal validation failed.' }
$renewal = $renewalOutput | ConvertFrom-Json
if (-not $renewal.is_ready -or $renewal.renewal_sha256 -ne $expectedRenewalSha -or $renewal.renewed_expires_epoch -ne 1793641948) {
  throw 'Existing renewal was not revalidated unchanged.'
}
```

### 3. Separately authorize sustained continuation

This step starts production. It starts May 31's first worker under the same
already reserved attempt, preserving max_attempts=1. No May 30 reconstruction
is requested; the original controller handles already accepted dates.

```powershell
Set-Location 'C:\Users\02011715\Documents\SignalForgeRuntime'

& .\.venv\Scripts\python.exe -B `
  .\tools\workflow\historical_replay\renew_sustained_active_lease_permit_v100.py `
  --resume-renewed `
  --authorize-sustained `
  --run .\artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\continuations\sustain103\run_manifest.json `
  --batch .\artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\batches\sustain103_0054\batch_manifest.json `
  --plan-sha256 b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c `
  --lease a8375546b0cb4b1ba570b099c33abd65 `
  --renewal .\artifacts\storage_governance\3638523009\permit_renewals\sustain103_a8375546b0cb4b1ba570b099c33abd65.json `
  --renewal-sha256 58a34daebd8dbe49dd8ece6c4ec46720ea37d8065d889a01acf76e1894e1d595
```

## Validation and limitations

- focused_test_results.json records 21 new tests, 8 prior disposition tests,
  14 renewal tests and compile checks for all five changed Python files.
- The subprocess fixture executes real renewal CLI handlers, the real worker
  launcher, v103's batch argument parser and the original batch worker's admission
  checks. A PowerShell subprocess exercises the documented flag sequence. The
  launch argv is recorded before the child entry file is substituted with the
  isolated fixture driver. Governance uses fixture records and the worker stops
  at a sentinel before registration/reconstruction. Direct-script imports are
  also tested without PYTHONPATH. No live engine canary was run.
- Tests cover omitted/incorrect/missing/mismatched batch paths before ownership,
  prior invocation compatibility, five interruption boundaries, idempotence,
  corrupt receipt/stop/renewal, conflicting authorization, live/reused owner,
  concurrent operator lock, source change, capacity denial, expiry, worker/output/
  checkpoint presence, unchanged retry policy and the prior published-date path.
- live_read_only_preflight.json proves the proposed transition and renewal binding
  against current live records without applying it. preservation_before.json and
  preservation_after.json cover 18 protected files, including workflow and terminal
  evidence. The final disposition receipt does not yet exist.
- The first isolated test iteration exposed a Windows path-length problem in
  fixture receipt names. Short deterministic receipt names and short fixture roots
  corrected it; failed fixture evidence remains under .isolated.
- The workflow/current Stage 15 pointers and latest sustain103 terminal failure
  describe different accepted workflow and execution records; both are preserved.
  This package does not advance either workflow pointer.


## Git review context and acceptance checks

**Live recovery has not been executed.** This is a tracked copy of the generated
`artifacts/current_run/553_repair_sustain103_worker_batch_parent_v100/RECOVERY.md`,
followed by Git review notes. The generated original and evidence package remain
unchanged and are excluded from version control. Original document SHA-256:
`8978e2e582ed82506b7b3179b198eb4e3901725d7f81c7943fbbbae939d8119e`.
Validated package envelope SHA-256:
`c989ccc5596904071e42566a9ffc5f66d00d78f9ff685586dcced89afcdc2ca1`.

The exact failure addressed was `Path(args.batch)` receiving `None` because the
renewed subprocess launcher and its forwarding into the original v103 worker both
omitted `--batch`. The parent became `FAILED_BLOCKED / RENEWED_WORKER_FAILED`
before May 31 worker registration. The batch and lease remain `RUNNING` with the
same reserved attempt (count 1). The preceding May 31 failed-attempt disposition
receipt and both failure records are preserved.

### Expected acceptance results and stop conditions

Review each step separately after its own explicit operator authorization:

1. Parent disposition returns exit 0, `is_ready: true`, decision
   `SUSTAIN103_WORKER_PATH_PARENT_DISPOSITIONED`, and `parent_phase: RUNNING`.
   It creates the immutable receipt and preserves the original plan/active batch.
   Batch, lease, owner, attempt count, May 30 receipt and checkpoint generation 2
   retain their bytes/state. Repetition before production advances returns the
   same receipt without a second transition.
2. Renewal validation/reuse returns `is_ready: true` and exactly the existing
   renewal hash/expiry above. It neither extends the permit nor authorizes
   production. Stop if the sidecar is absent, expired or has changed bindings.
3. Separately authorized sustained continuation carries the validated original
   `--batch` path through both subprocess boundaries. May 31 may start only its
   already reserved first worker after original admission checks. May 30 stays
   accepted and is not reconstructed. Stop on any blocker or unexpected change
   in state, ownership, sources, capacity, publication or retry policy. A failure
   requires diagnosis and its own governed disposition; never clear records or
   substitute a plan, permit or lease.

The original 43 focused tests passed (21 integration/disposition, 8 predecessor
disposition, 14 renewal). Fixtures stop before production worker registration
and reconstruction. Tests cover both subprocess forwarding boundaries and the
original v103 parser. Compile checks use `compile()` without writing bytecode
alongside pinned sources. The commands above match actual CLI definitions.
Publishing this commit grants none of the three live operator authorizations.

Commit validation reran all 43 tests in the original workspace and in an isolated
review worktree, with compile checks for all 29 selected Python files in both.
The legacy 14-test renewal suite hashes the canonical parent/batch paths even
with fixture records: an isolated checkout therefore needs fixture files at
those two paths and its own `.venv` interpreter/packages. Validation supplied
small placeholder files only inside the isolated review worktree; no production
evidence was copied or changed. The first isolated renewal run failed because its
parent fixture was absent; all 14 passed after adding that fixture. These local
fixture files are excluded from the commit. Run the three focused suites as
separate Python processes to preserve their existing module-isolation behavior:

```powershell
& .\.venv\Scripts\python.exe -B .\tests\test_sustain103_worker_batch_parent_v100.py
& .\.venv\Scripts\python.exe -B .\tests\test_sustain103_failed_attempt_disposition_v100.py
& .\.venv\Scripts\python.exe -B .\tests\test_sustain103_active_lease_permit_renewal_v100.py
```

### Branch scope and runtime prerequisites

The review branch starts at GitHub main commit
`7027ebba8acbea3d3c457fbd2df04284904eeab7`. The unrelated local research commit,
workflow edits, runtime artifacts, permit files, secrets and datasets are excluded.
This source snapshot supports review of the existing governed runtime. A fresh
checkout lacks local evidence, historical source snapshots, accepted outputs,
plan, lease and permit required for production; it is not a replacement runtime
or deployment authorization. The existing runtime must retain all 73 original
source bindings. Trading-engine and Stage 02-13 adapter changes from unrelated
local work are excluded. Stage 14 and performance execution are not authorized.

The previously untracked recovery/storage imports required by the validated
adapters are included unchanged. No predecessor implementation was edited. The
source hashes below use original file bytes. The narrowly scoped `.gitattributes`
rules preserve each included file's original line endings and source hash. Replacing the
live tree with this older Git base would violate original source bindings.

### Exact committed source and test inventory

| File | SHA-256 |
| --- | --- |
| `src/signalforge/runtime/storage_atomic_promotion_v100.py` | `76a2a1c5e421fd2288ae07e605c3f5c1731caebb6def506c42ed639016c358e9` |
| `src/signalforge/runtime/storage_atomic_promotion_v101.py` | `ba07ea8367899fc11c2f11efaf2e8b49af678bbf17fccc5dcc7654fa0a414b51` |
| `src/signalforge/runtime/storage_governance_closed_lease_archive_v100.py` | `e97efb51790999c636fc19aee17d9c48c80489a3e775b648ba65eaefb42c7b09` |
| `src/signalforge/runtime/storage_governance_failed_lease_disposition_v100.py` | `2dcad20a9b624943a48bd398f4953688c1bf290aac7993fc84e5040a274b9534` |
| `src/signalforge/runtime/storage_governance_v100.py` | `4560c1b6a006f25f80ed61f71af03f4cbe09f496cb46676a5b41735f4592ac2e` |
| `src/signalforge/runtime/storage_governed_extent_writer_v100.py` | `fcf340bb8f61b0f1bd37f373047f9c5713d1e8e7d31ca5d98fbaab14c47b42ba` |
| `tests/sustain103_renewed_chain_fixture_v100.py` | `8f17c5515b16999d3b050ef872058c81ab9b943180f5ef568caf658b82fcf013` |
| `tests/test_sustain103_active_lease_permit_renewal_v100.py` | `1e486fd5e6561153093d6d42743a36e14d96346e23aae5bd142463ebb74d382b` |
| `tests/test_sustain103_failed_attempt_disposition_v100.py` | `04dbb83960da4d4b5034c204ae52462795dd431c21930141e20df7ed074c2847` |
| `tests/test_sustain103_worker_batch_parent_v100.py` | `d100ae654de5238363bc72cf48681382e0784f5793175c0b0e367a9336b78ad8` |
| `tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v100.py` | `291179ad2f9145cab900991e7dd891bdbbddb7877f5d6aea647126c018d0ca86` |
| `tools/workflow/historical_replay/continuous_production_recovery_v100.py` | `6ad5ff83d25a0419e7f499cd8b1706119962e20bede724f8a50bb6eb16ce084a` |
| `tools/workflow/historical_replay/continuous_production_recovery_v101.py` | `4e56767eb54cc73001aded500ca49ed57d406b28f1eb1ce1a7c7561f266b5c67` |
| `tools/workflow/historical_replay/continuous_production_recovery_v102.py` | `bef9f43e8e6b0282fe1526ce251a4445092008609db022f12e9aee49a610741d` |
| `tools/workflow/historical_replay/continuous_production_recovery_v103.py` | `6d986faa71a7167f873a3761560cf291794836222bcbb6a34b479328bc0c7362` |
| `tools/workflow/historical_replay/current_owner_dynamic_shard_executor_v100.py` | `7bc4e8302f4ce62cd181a399c3fef20de91ad95fc7688a2704f17fdb652cf82b` |
| `tools/workflow/historical_replay/failed_lease_source_compatibility_v100.py` | `3df3223ddd9235889e220121c76f357fb62026a6b6446dcd14dd777b256504b0` |
| `tools/workflow/historical_replay/production_configuration_qualification_v100.py` | `a5f5a77c19eb3670afc49cf8f889bb78ff77f31eb7cfaeacb21e295d3d4486c4` |
| `tools/workflow/historical_replay/production_date_owned_scratch_release_v100.py` | `090e7fe40a5cf2b3de1761827e7248e59949a2b335a22766f49ef68bd3af2a5d` |
| `tools/workflow/historical_replay/production_immutable_reference_receipt_v100.py` | `0d457a3d81485a95095000ee9fd567a2fe1aeed7542da6de480321d8b7dc1647` |
| `tools/workflow/historical_replay/production_storage_governed_recovery_lifecycle_v100.py` | `b3a61b999c3cad655fa4c5753d21fde370a3b650598dd1982bff4cf954f0ffea` |
| `tools/workflow/historical_replay/renew_sustained_active_lease_permit_v100.py` | `cf5858da7da444968bb21377671b00e0ac3a5801a6a8c720cfbbdacbc585f2e5` |
| `tools/workflow/historical_replay/sealed_failed_worker_reuse_v100.py` | `11ee123e6746169bce89dfb85338291cb1722a3953d614e6e7a282c3ada5962e` |
| `tools/workflow/historical_replay/storage_governed_publication_boundaries_v100.py` | `066c114798329bca9b04b35dfbdc01af2180e67df96b20fa9b213278f9b0ce47` |
| `tools/workflow/historical_replay/storage_governed_recovery_lifecycle_v100.py` | `18a0b3b8c6b89fed0b0af7043f700abd7e84a4ed85cd37441cb646f18f18ba70` |
| `tools/workflow/historical_replay/sustain103_failed_attempt_disposition_v100.py` | `92c062a6d89c31440aba7b5dc5dbc4657384806cc895d0d28f24eee086a766f5` |
| `tools/workflow/historical_replay/sustain103_worker_path_parent_disposition_v100.py` | `3884d1965ab20a9e5e203392d789f5a5e5f51ba621d28a64fa5a8efc8d50d830` |
| `tools/workflow/historical_replay/validate_production_recovery_execution_mode_v100.py` | `7d40bba28fcbd84346829fa9350885a939cc42499092c398372e49d65962b004` |
| `tools/workflow/historical_replay/validate_two_group_storage_governed_recovery_canary_v100.py` | `5b00d0f6798b51f80926477259a2424e47830f014e627e980e8621e6f5535892` |
