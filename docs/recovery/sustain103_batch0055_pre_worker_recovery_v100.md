# sustain103 batch 0055 June 8 pre-worker recovery v100

## Status

This package implements and validates a narrowly scoped recovery for the
`BATCH_MANIFEST_PATH_MISMATCH` stop. It has **not** applied the disposition,
issued or renewed a permit, or started sustained production. The commands below
are for separate operator authorizations and review; they were not executed.

The accepted `workflow/current` pointers were left unchanged. Their current next
gate remains the D+1 Stage 15 replay. The latest run output remains the separate
sustain103 blocked result.

## Failure and live bindings

The 0054 renewal adapter validates its worker path against batch
`sustain103_0054`. Its worker guard remained installed after the unchanged v103
controller advanced to batch `sustain103_0055`. The controller passed the 0055
manifest to the 0054 guard, which correctly stopped at
`BATCH_MANIFEST_PATH_MISMATCH` before the June 8 child worker was launched. The
guard is not loosened by this recovery.

Read-only reconciliation verified these live identities:

| Record | Identity or digest |
| --- | --- |
| Continuation | `sustain103` |
| Parent plan SHA-256 | `b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c` |
| Failed parent manifest inner digest | `87fe6f05f3df2dc3858ff976ac74e91ef407a7bef6e02456c967618a3cb5c222` |
| Parent manifest file SHA-256 | `27755bfe11aec0bacb1ac45a22194614abeea69e5989cbac7a2e5dd24b66f500` |
| Batch | `sustain103_0055` |
| Batch 0055 plan SHA-256 | `e7d3915c5d56f93830485434583d9d36363c79ad03dc6255e4f48d9dfa12140a` |
| Failed batch manifest inner digest | `8e9b585a8b3c0515d934156bd718d85d2a4a1e9f8319653d53770f5d833eda58` |
| Failed batch manifest file SHA-256 | `60fdfc4031b1a674aca3fff88116cc5cac497b24293ea9aff09060c5cd526902` |
| Batch 0055 lease | `623ce0c055bd4f4887811d091716af82` |
| Failed lease record digest | `e506ae438b81a56dd44320f5bf719cc98e56b0345353c663cd404d44ecd65e9a` |
| Date and reserved attempt | `2023-06-08`, `8e8db52119d64047b6a051860a70f61c` |
| Stop record | `stop_623ce0c0_0d25a3d7.json`, SHA-256 `1a14142c758843eb39f5fb2f3b65293d009001287fe9a06d8d5d8861b93b12fc` |

The parent and batch are `FAILED_BLOCKED`; the lease is `FAILED_BLOCKED`; the
June 8 attempt count is 1 with `start_allocated=0`. Its recorded controller
identity (PID 12428, start value 134369466558008481) was not present during
process reconciliation. The adapter checks for a live or reused PID again at
disposition and resume time.

June 8 has no registered worker, scratch directory, worker result marker,
sealed artifacts, publication staging or intent, accounting, accepted result,
or batch 0055 checkpoint. The adapter verifies the live records and the known
date-owned paths before it can create a disposition receipt.

## Accepted evidence and permits

Batch 0054 is `COMPLETE` and its lease is closed. Its checkpoint remains
generation 8. The batch 0054 manifest inner digest is
`3728d43367b272d043917aea1661783dedc6ec714b1d20a6024115c4dcb1dfa2`; the
checkpoint inner digest is
`28b6dac5f36f8b9614b1feb4e4356be02c8bc2484679b8e8934ad90a4b28dc03`.
June 6 and June 7 remain `COMPLETE_ACCEPTED`, published, and accounted for;
their physical acceptance receipt hashes match the batch, parent, and
checkpoint records:

- June 6: `1e832042e45c1b8cc08bc537b400465c7b3230838721460545948030ddee934c`
- June 7: `44ae4d4c53b4926d5db7d06cec583cd8ecc6313f5da457c0a358b8b93973010a`

The parent and batch source maps match. All 73 pinned source files were
physically checked; their map digest is
`ff268c60785520caf0ad1089590ff6c593a50ccfb4bf7eb7e8a44edab85ff457`.
The disposition records these bindings and protects the batch 0054 manifest,
checkpoint, June 6 and June 7 physical receipts, and June 8 stop record. It
does not change the parent plan, source map, accepted entries, or checkpoint.

Batch 0055 has its own `BOUNDED_BATCH` permit, SHA-256
`35eca567dccf799cb8b8335b16f328e9c0ddb196a715ec48f2982671fbbe944f`. It covers
June 8 through June 20, has `max_attempts=1`, `retry_dates=[]`, and expires at
`2026-10-21 08:30:14 UTC`. The live adapter rechecks its expiry, policy hash,
controller hash, source pins, and capacity at execution time. The old batch
0054 renewal is not imported, read, or used. Its lease/date scope cannot
authorize batch 0055; a test substitutes 0054 renewal evidence and confirms the
0055 permit gate rejects it.

At the last capacity observation, available disk was 201,003,147,264 bytes and
the governance requirement was 170,579,431,659 bytes. Live disposition also
requires 2 MiB of control headroom and uses the existing governance calculation,
including the 70 GiB hard floor, reserves, and all active reservations.

## Recovery behavior

The new adapter, [sustain103_batch0055_pre_worker_recovery_v100.py](../../tools/workflow/historical_replay/sustain103_batch0055_pre_worker_recovery_v100.py),
is pinned to this exact parent, batch, lease, June 8 attempt, stop record, and
plan identities. It requires explicit disposition authorization and a nonempty
operator identity. It proves the absence of worker and date output evidence,
checks stale ownership, revalidates capacity and source bindings, and writes an
immutable receipt before transitioning any live record.

The receipt preserves the original failed parent, batch, lease, stop record,
owner identity, June 8 attempt, source map, accepted checkpoint proof, and
terminal failure output. Recovery is interruption-safe: it restores the lease
reservation first, then the batch manifest, then the parent manifest. Pending
receipt and manifest stages are retained. A retry accepts only the original
preimage or its exact receipt-bound transition. It blocks on changed evidence,
live or reused ownership, an expired permit, insufficient capacity, or any
June 8 output.

The disposition leaves the same attempt ID and count 1 in place, sets that
reserved attempt back to `RUNNING`, and does not create a retry attempt or alter
`max_attempts=1` / `retry_dates=[]`. The receipt records that sustained
production and permit issuance were not authorized by the disposition.

The separate resume mode installs a one-attempt hook for this exact
receipt-bound June 8 reservation and delegates the remainder to the original
v103 continuation and batch controller. The standard v103 worker launcher
receives the batch 0055 path, lease 0055, and batch 0055 permit. It does not use
the batch 0054 renewal adapter. The hook starts only if the reservation is
still untouched; the original worker then applies its usual admission,
capacity, publication, and accounting gates. Accepted historical dates are
verified through their existing receipts and are not reconstructed.

## Separately authorized operator commands

Run these steps separately and review the result after each. The first command
mutates only the immutable disposition receipt, lease 0055 state, batch 0055
manifest, parent continuation manifest, and shared terminal output files. It
does not modify the plan, permits, accepted checkpoint, source bindings, or
accepted date records.

### 1. Explicitly authorize and apply the failed-state disposition

```powershell
Set-Location 'C:\Users\02011715\Documents\SignalForgeRuntime'

& .\.venv\Scripts\python.exe -B `
  .\tools\workflow\historical_replay\sustain103_batch0055_pre_worker_recovery_v100.py `
  --apply-disposition `
  --authorize-pre-worker-disposition `
  --authorized-by 02011715 `
  --run .\artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\continuations\sustain103\run_manifest.json `
  --batch .\artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\batches\sustain103_0055\batch_manifest.json `
  --plan-sha256 b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c `
  --batch-plan-sha256 e7d3915c5d56f93830485434583d9d36363c79ad03dc6255e4f48d9dfa12140a `
  --failed-parent-sha256 87fe6f05f3df2dc3858ff976ac74e91ef407a7bef6e02456c967618a3cb5c222 `
  --lease 623ce0c055bd4f4887811d091716af82 `
  --attempt-id 8e8db52119d64047b6a051860a70f61c

if ($LASTEXITCODE -ne 0) { throw 'Batch 0055 pre-worker disposition did not complete.' }
```

Expected decision: `SUSTAIN103_BATCH0055_PREWORKER_DISPOSITIONED`, with the same
June 8 attempt ID and attempt count 1. Stop if the command reports a changed
identity, active/reused owner, worker/output evidence, source change, capacity
denial, or permit expiry. Do not edit or clear any failed evidence.

### 2. Review the immutable disposition receipt

```powershell
$dispositionPath = 'C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\storage_governance\3638523009\failed_continuation_dispositions\sustain103_0055_2023-06-08_8e8db52119d64047b6a051860a70f61c.json'
$disposition = Get-Content -LiteralPath $dispositionPath -Raw | ConvertFrom-Json
if ($disposition.disposition.authorized_by -ne '02011715') { throw 'Disposition authorizer differs.' }
if ($disposition.disposition.authorization.sustained_production_authorized -ne $false) { throw 'Disposition cannot authorize production.' }
if ($disposition.disposition.authorization.permit_issuance_authorized -ne $false) { throw 'Disposition cannot authorize permit issuance.' }
$dispositionSha = $disposition.sha256
```

Review the receipt, parent, batch, lease, stop record, source bindings, and
unchanged checkpoint before the next authorization. The receipt hash is passed
to the resume command so it cannot silently select a different disposition.

### 3. Separately authorize sustained production continuation

This command starts production. It invokes the original v103 continuation
controller after verifying the exact disposition receipt and current batch 0055
permit. It does not issue or reuse a batch 0054 renewal.

```powershell
& .\.venv\Scripts\python.exe -B `
  .\tools\workflow\historical_replay\sustain103_batch0055_pre_worker_recovery_v100.py `
  --resume-after-disposition `
  --authorize-sustained `
  --run .\artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\continuations\sustain103\run_manifest.json `
  --batch .\artifacts\current_run\536_capacity_capped_production_recovery_batch_v100\batches\sustain103_0055\batch_manifest.json `
  --plan-sha256 b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c `
  --lease 623ce0c055bd4f4887811d091716af82 `
  --attempt-id 8e8db52119d64047b6a051860a70f61c `
  --disposition-sha256 $dispositionSha

if ($LASTEXITCODE -ne 0) { throw 'Sustained continuation did not complete.' }
```

Stop on any new blocker or unexpected state change. If the batch 0055 permit is
expired when either authorized step is attempted, stop for a separately
governed renewal specific to lease 0055. The batch 0054 renewal is not a
substitute. Do not raise the attempt limit, add retry dates, change plans, or
reconstruct May 30 through June 7.

## Isolated validation

Run the focused isolated suite from the repository root:

```powershell
& .\.venv\Scripts\python.exe -B .\tests\test_sustain103_batch0055_pre_worker_recovery_v100.py
```

The 9 passing tests cover wrong identities and missing authorization,
same-attempt idempotence, all receipt/lease/batch/parent interruption points,
live and reused owners, corrupt stop/receipt/acceptance evidence, expired
permit, rejection of batch 0054 renewal authority, capacity denial, source-pin
mismatch, physical scratch rejection, direct-script imports without
`PYTHONPATH`, and a Windows PowerShell subprocess through the v103 controller,
batch 0055 launcher, and original batch worker argument parser. The worker
fixture stops at `attach_worker`; it registers no worker and starts no
reconstruction. No production continuation, historical date, Stage 14, or
performance recomputation was run.
