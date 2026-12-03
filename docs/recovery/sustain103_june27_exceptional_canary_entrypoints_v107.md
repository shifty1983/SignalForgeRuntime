# June 27 exceptional canary entrypoints v107

## Qualification status

`PRODUCTION_ENTRYPOINTS_QUALIFIED` for owner review of the isolated interfaces. This is not live authorization and does not prove genuine June 27 acceptance.

Candidate ZIP: `artifacts/current_run/sustain103_june27_production_entrypoints_v107/sustain103_june27_production_entrypoints_v107.zip`
SHA-256: `bd8a105098d3274da414d0266396fafea88344f7d10e7f938b8eba38016b64ba`
26-source inventory SHA-256: `45e6f6a4cdf9298a3329efd084afc8e951d62448881ef352e9329449e9258e2e`
Validation report SHA-256: `c8b02d4163ec63a2328032cdeb8bfd270b68b5ca3e28d3edcbdd2850e140cade`

The exact source hashes are recorded in `source_inventory_v107.json`; predecessor package and evidence identities are in `predecessor_evidence_references_v107.json`.

## What the Windows qualification exercised

- The V102 administrative append CLI ran the fixed deferral, policy, source qualification, and exceptional-attempt decision lifecycles against an isolated copy of accepted events 1-18. It verified sequence progression 18 to 24 to 30 to 36 to 42 and byte-identical preservation of events 1-18.
- The V101 read-only source-transition bridge verifies the full V102 chain, then runs unchanged V100 Gate 536/Gate 547 checks against the exact accepted first-18-event projection. Its effective map digest is `a074e74cb1bb0b89881ecd1196555a47c665eaadb78762363278962643c6a9c4`.
- The V104 `prepare` CLI consumed an isolated original-v103-shaped preflight, verified the 443-date proof and control references, and wrote a distinct June 27-only candidate manifest and prefix reference. It left the preflight file unchanged and created no lease or worker.
- The V104 `execute` CLI launched the original v103 `main()`/`BatchController.execute()` and worker CLI in Windows subprocesses. The original storage admission, worker registration/PID identity checks, archive and receipt handling, publication, accounting, checkpoint, scratch release, and lease completion code paths were exercised. `.venv\Scripts\python.exe`, zstandard, and controller/worker path-plus-hash bindings were verified.
- The fixture explicitly substitutes synthetic reconstruction and the `accept_production_date` result adapter. It does not prove genuine June 27 production output acceptance. The original production `accept_production_date()` method was separately called and rejected fixture results with `REAL_SINGLE_PASS_RESULTS_REQUIRED`.
- Fixture authorization is accepted only when manifest, authorization, registry, prefix reference, and launcher are inside the designated isolated roots. The one-date plan is exactly `2023-06-27`; June 28 cannot be launched by this plan.

## Reproduction commands

Run from the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests\test_signalforge_admin_registry_successor_v102.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests\test_sustain103_june27_one_date_successor_v104.py
```

Results: registry suite 10 passed; V104 entrypoint suite 3 passed. Package ZIP integrity, all 26 source snapshots, and Python compilation passed.

## Future command sequence after separate approvals

The V102 and V104 CLI shapes below were reproduced in isolated Windows subprocesses. The original v103 preflight CLI is existing code, but was not rerun here because its accepted-date scan is outside this bounded task. The authorization-record paths and plan hash are outputs of later owner decisions/preflight; they do not exist as live inputs today. Do not run them until the corresponding owner decision and source package are accepted.

1. **Accept the deferral supplement and exact V102 registry implementation/source package.** The current V100 registry remains at sequence 18; it cannot consume V102 event records. This acceptance must precede any V102 canonical append.
2. **Record journal-gate deferral** with the V102 CLI. The decision must bind the then-current registry head and explicitly leave the journal unaccepted/inactive:

   ```powershell
   $Repo = (Get-Location).Path
   $Python = Join-Path $Repo '.venv\Scripts\python.exe'
   $Registry = Join-Path $Repo 'workflow\governance\decision_registry_v100'
   $Decision = '<owner-approved DEFER decision record path>'
   if (-not (Test-Path -LiteralPath $Decision -PathType Leaf)) { throw 'Missing approved decision record' }
   & $Python -B -m tools.workflow.governance.signalforge_admin_registry_successor_v102 defer-journal --repo $Repo --registry $Registry --decision $Decision --live-authorized
   if ($LASTEXITCODE -ne 0) { throw 'Deferral append failed' }
   ```
3. **Accept the June 27 exception policy and prefix-reference erratum**, then append the separately approved decision:

   ```powershell
   $PolicyDecision = '<owner-approved policy decision record path>'
   if (-not (Test-Path -LiteralPath $PolicyDecision -PathType Leaf)) { throw 'Missing approved policy decision record' }
   & $Python -B -m tools.workflow.governance.signalforge_admin_registry_successor_v102 accept-exception-policy --repo $Repo --registry $Registry --decision $PolicyDecision --live-authorized
   if ($LASTEXITCODE -ne 0) { throw 'Policy acceptance append failed' }
   ```
4. **Qualify the exact source set/effective map** with its separate owner decision:

   ```powershell
   $SourceDecision = '<owner-approved source qualification decision record path>'
   if (-not (Test-Path -LiteralPath $SourceDecision -PathType Leaf)) { throw 'Missing source qualification record' }
   & $Python -B -m tools.workflow.governance.signalforge_admin_registry_successor_v102 qualify-exception-source --repo $Repo --registry $Registry --decision $SourceDecision --live-authorized
   if ($LASTEXITCODE -ne 0) { throw 'Source qualification append failed' }
   ```
5. **Record the separate exceptional-attempt authorization**, then append it with its owner decision. It must bind original attempt `b6d0a70da88a4888903ee5d6734b9158`, UNKNOWN_PHASE, attempt count 1, max_attempts 1, retry_dates empty, the new exception attempt identity, plan/source/prefix hashes, and original failure evidence:

   ```powershell
   $ExceptionDecision = '<owner-approved exceptional-attempt decision record path>'
   if (-not (Test-Path -LiteralPath $ExceptionDecision -PathType Leaf)) { throw 'Missing exceptional-attempt decision record' }
   & $Python -B -m tools.workflow.governance.signalforge_admin_registry_successor_v102 authorize-june27-exception --repo $Repo --registry $Registry --decision $ExceptionDecision --live-authorized
   if ($LASTEXITCODE -ne 0) { throw 'Exceptional-attempt authorization append failed' }
   ```
6. **Create an ordinary one-date v103 preflight** (no production execution):

   ```powershell
   & $Python -B tools\workflow\historical_replay\capacity_capped_production_recovery_batch_v100.py --preflight --batch-id sustain103-june27-canary --max-dates 1
   if ($LASTEXITCODE -ne 0) { throw 'One-date preflight failed' }
   ```
7. **Bind that plan through V104 `prepare`** only after confirming its selected dates are exactly `["2023-06-27"]`. Supply the existing admission-state path read-only for accepted-prefix evidence:

   ```powershell
   $Preflight = '<preflight manifest path printed by v103>'
   & $Python -B tools\workflow\historical_replay\sustain103_june27_one_date_successor_v104.py prepare --repo $Repo --batch $Preflight --registry $Registry --state (Join-Path $Repo 'artifacts\storage_governance\3638523009\admission_state_v100.json')
   if ($LASTEXITCODE -ne 0) { throw 'Successor candidate preparation failed' }
   ```

   Review the resulting plan/permit/prefix digests. Preparation creates no lease. A new lease is admitted only by the original controller after the storage capacity and ownership checks pass.
8. **Record a distinct live-continuation owner decision** binding the resulting plan, permit, exception event, prefix reference, source-map digest, date, and expiry. This is separate from the exception-attempt decision. No live authorization record currently exists.
9. **Execute only the bound June 27 candidate** using V104 `execute`; the command shape is the same one exercised in the isolated subprocess test:

   ```powershell
   $Batch = '<V104 successor manifest path>'
   $PlanSha256 = '<plan_sha256 printed by prepare and approved in the live decision>'
   $Authorization = '<separately approved LIVE_PRODUCTION_CONTINUATION record path>'
   $PrefixReference = '<prefix_reference_path printed by prepare>'
   & $Python -B tools\workflow\historical_replay\sustain103_june27_one_date_successor_v104.py execute --repo $Repo --batch $Batch --plan-sha256 $PlanSha256 --authorization $Authorization --registry $Registry --prefix-reference $PrefixReference --live-authorized
   if ($LASTEXITCODE -ne 0) { throw 'June 27 canary stopped; reconcile its durable state before any further action' }
   ```

No command here authorizes June 28. Any later historical date requires a separate permit and owner authorization.

## Current stop conditions

- The administrative registry remains sequence 18, head `1d48249cb7ad34e4c6d505291ad9dbe1403e33b9a8512194422aabb93d4d1bbd`; the V102 candidate and deferral supplement are not accepted or activated.
- The June 27 exception policy/source gates, exceptional-attempt decision, new permit/lease, and live continuation decision are not recorded.
- The positive execution rehearsal uses synthetic reconstruction/acceptance and must not be represented as genuine historical acceptance. The real production single-pass acceptance path remains a monitored live-canary criterion.
- June 26 remains accepted at checkpoint generation 3. The accepted prefix remains 443 dates through June 26. June 27 remains FAILED_BLOCKED / UNKNOWN_PHASE with attempt count 1, max_attempts 1, retry_dates empty. The original plan SHA-256 remains `b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c`.
- No live registry append, permit issuance, lease admission, reconstruction, or continuation occurred in this task.
