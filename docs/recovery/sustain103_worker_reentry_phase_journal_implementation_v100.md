# sustain103 prospective phase-journal foundation v100

**Implementation review status: READY_FOR_PRODUCTION_HOOK_REVIEW for the isolated v103 worker-entry boundary. BLOCKED_FOR_PRODUCTION_QUALIFICATION and BLOCKED for live re-entry.**

This is a development record for [the governance approval package](sustain103_worker_reentry_governance_approval_package_v100.md) and [the draft contract proposal](sustain103_pre_reconstruction_worker_reentry_contract_proposal_v100.md). Neither document has been accepted as policy. This implementation is fixture-only, is not imported by the v103 controller or worker, and grants no production authority.

## Implemented in isolation

`src/signalforge/runtime/historical_execution_phase_journal_v100.py` provides a fixture-scoped append-only JSONL phase journal. Construction fails unless the caller explicitly supplies `fixture_only=True`. The module does not modify or project into storage-governance state.

Each record is canonical JSON with a sequence number, unique event ID, immutable context, previous-record digest, and record digest. Append uses an in-process lock plus a Windows `msvcrt` byte-range lock, flushes and calls `fsync`, and revalidates the chain before accepting another record. An identical repeated event ID returns the original record; a conflicting reuse, malformed record, hash mismatch, broken sequence, or incomplete tail fails closed. It never truncates or repairs a partial journal.

The context binds continuation, batch, lease, date, attempt ID/count, `max_attempts`, `retry_dates`, parent and batch plan hashes, source-binding hash, permit hash, and accepted checkpoint generation. Events cover reservation, invocation creation, worker registration, reconstruction entry, sealed outputs, publication intent/commit, publication reconciliation, acceptance, failure, interruption, and fixture-only re-entry disposition.

Worker registration stores the worker PID/start identity, worker parent identity, launcher PID/start identity, and controller PID/start identity. Windows subprocess qualification found that the virtual-environment launcher PID returned by `Popen` can differ from the Python worker PID. The fixture records this chain explicitly and rejects an inconsistent parent/launcher relationship; it does not collapse the launcher and worker identities.

The journal validator enforces ordered phases, one reservation identity, immutable attempt policy, one disposition-authorized successor invocation at most, matching successor interpreter/code hashes, and no re-entry after any reconstruction-entry event. A post-publication interruption must record a separate reconciliation identity and matching receipt/accounting/checkpoint evidence before acceptance can be appended.

The fixture re-entry record validates binding structure and requires disposition, policy, process-exit, ownership, permit, capacity, and source-validation digests plus positive fixture gate results. These are **test attestations only**: this module does not verify signatures, query live ownership, validate a real permit, measure capacity, or authorize an operator. Those checks must be implemented behind approved governance interfaces before any production integration.

## Contract mapping and deferred behavior

| Existing seam | Current behavior | This change |
|---|---|---|
| `storage_governance_v100.py:attach_worker()` | Requires an empty worker list and appends one process identity | Unchanged; no worker history is cleared or rewritten |
| `storage_governance_v100.py:reserve_date()` | Owns reservation, attempt increment, and retry checks | Unchanged; journal records the bound policy but cannot reserve or retry |
| `production_storage_governed_recovery_lifecycle_v100.py:reconstruct_once()` | Existing production reconstruction entry | Unchanged and not wrapped; no phase marker is inserted into live calls |
| v103 controller and renewed worker launcher | Existing permit-bound process launch | Unchanged; new module is not imported or called |
| lease/attempt and parent/batch manifests | Current production state projections | Unchanged; no migration or projection updates |

The journal's event order is prospective fixture behavior only. The current proposal's attempt/invocation distinction, one-successor limit, append-only production worker ledger, durable write-ahead reconstruction marker, cross-run attempt inheritance, and state-transition projection remain **unapproved and not implemented in production**. June 27 remains `UNKNOWN_PHASE`; no phase event was created for that legacy attempt. No retrospective classification was attempted.

## Validation

Focused Windows run, using the repository `.venv` interpreter:

```text
python -m pytest -q -p no:cacheprovider -p no:tmpdir tests/test_historical_execution_phase_journal_v100.py
29 passed
```

Compile check passed for the implementation and focused test module. The tests cover normal fixture lifecycle through acceptance; missing/invalid/corrupt/incomplete journals; hash and context tampering; invalid phase order; immutable attempt policy; failed ownership, permit, capacity, and source attestations; PID/start and process-chain mismatch; code-binding mismatch; fixture-only authorized same-attempt re-entry; rejection after reconstruction entry; one-successor limit; disposition interruption/idempotence; concurrent duplicate event append from Windows subprocesses; post-publication interruption/reconciliation; and a new-batch/new-permit journal boundary.

Actual Windows subprocess cases launch `.venv\Scripts\python.exe`. They verify native worker and launcher identities, an import failure before reconstruction, an explicitly fixture-authorized same-attempt successor, and `zstandard` import in the successful fixture worker. These are journal/fixture rehearsals, not calls through the original v103 controller, storage admission, production publication adapter, or historical engines. No Stage 02–13 reconstruction was executed.

The first test setup attempted to use Python-created temporary directories and encountered `WinError 5` under this managed Windows environment. The tests were rerun successfully with a PowerShell-precreated isolated fixture directory. Twenty-one test-created directories from the failed setup are ACL-protected and could not be removed by the current process; they are not production artifacts and were left untouched rather than changing permissions. The successful fixture directory and its files were removed.

## Gate 536 source qualification

The accepted Gate 536 pins remain unchanged:

| File | Accepted pin | Current physical SHA-256 | Status |
|---|---|---|---|
| `src/signalforge/runtime/storage_governance_v100.py` | `5d38a1b2025695b96114a032e3c2f7683ce8aac7decbef4f3b6c9262c74eac5e` | `4560c1b6a006f25f80ed61f71af03f4cbe09f496cb46676a5b41735f4592ac2e` | Exact one-guard transition evidence exists in Gate 547 and is checked by `tools/workflow/historical_replay/failed_lease_source_compatibility_v100.py`; retain and use that narrow verifier. |
| `tests/test_production_recovery_execution_v100.py` | `181263ff75e724ee2e33d8d33b08154c6c8952272a50798e8431b6b775dfb595` | `2d3a94d0951be843b6be6f73e55699e2c3532dd98e44fb332ff2cdc608c9cb54` | No accepted byte-exact transition was established. Requires the existing source/package qualification process; do not change the Gate 536 pin in place. |

This implementation did not modify either file or perform a qualification transition. **Production qualification remains blocked** until the test-source mismatch has been reviewed and a successor source/package set is accepted.

## Isolated v103 controller observation harness

`tests/test_v103_phase_journal_integration_harness_v100.py` adds a fixture-only harness around the original `capacity_capped_production_recovery_batch_v100.BatchController.execute` and the real fixture-mode `ProductionVolumeGovernance`. It uses the controller's existing `worker_runner`, `lifecycle_factory`, and `selection_loader` injection seams. The worker subprocess is launched with `.venv\Scripts\python.exe`; it registers through `attach_worker()`, records the actual Windows PID/start identities, and writes only a synthetic governed result marker. The test-only reconstruction boundary appends a phase marker and performs no historical work. It does not call `BatchController.main()`, the default `fresh_worker()`/`worker()` production path, `reconstruct_once()`, or Stage 02-13 engines.

The harness passed three Windows subprocess cases: (1) registered worker failure before its fixture marker, (2) failure after the marker, and (3) fixture acceptance through the existing controller and publication/checkpoint fixture lifecycle. The successful case completed two dates in fixture batch 0001 and then admitted a new lease/permit and completed a date through a fresh controller in fixture batch 0002. Each date has its own journal context; the boundary test confirms the second context names batch 0002 and its distinct lease. Attempt count remains one and `retry_dates` remains empty. This earlier fixture harness modeled the child/controller/launcher fields; the actual Windows process ancestry is measured by the additional rehearsal below.

The journal and harness together passed 32 focused tests on Windows. This includes append interruption/incomplete-tail rejection, replay/idempotence, hash-chain corruption, conflicting identities, transition order, concurrent append, publication interruption/reconciliation, the new-controller/new-permit batch boundary, and the three original-controller fixture cases above. Compile checks and `git diff --check` passed. The controller harness substitutes a deterministic fixture qualification callback because the live Gate 536 pins do not match both current source files; it never changes those accepted pins. This is not a production qualification workaround.

## Actual v103 worker-entry rehearsal (bounded correction to the prior report)

The preceding callback harness did **not** close the real worker-entry gap. The following additional Windows test now invokes the actual v103 entry functions in an isolated one-date fixture. It does not activate the phase journal in production and does not invoke historical calculations.

The tested path is:

1. Call the original `capacity_capped_production_recovery_batch_v100.main()` with the real `--execute --batch ... --plan-sha256 ...` CLI arguments.
2. The original CLI constructs and runs `BatchController.execute()` and its actual date reservation. A test observer appends `ATTEMPT_RESERVED` after the actual `reserve_date()` transaction commits.
3. The observer appends `WORKER_INVOCATION_CREATED`, then delegates to the original `fresh_worker()`. That function starts a Windows subprocess using `sys.executable` and the original worker flags.
4. The subprocess imports `zstandard` 0.25.0 from the repository `.venv`, imports the original v103 batch module, and calls its actual `main()` with `--worker --batch ... --state ... --lease ... --date ...`.
5. The original `worker(args)` executes the real `attach_worker()` storage registration, constructs the actual `DateOwnedScratchRecoveryLifecycle` class (the `ImmutableReferenceQualifiedLifecycle` adapter chain), and calls the actual `ProductionRecoveryLifecycle.reconstruct_once()` implementation.

The test keeps all state in an isolated fixture. The worker's constructor receives `fixture_mode=True` through a test-only wrapper because the original worker omits that argument and production defaults it to `False`; after construction, the post-entry case changes only the fixture object's `fixture` flag to pass the existing `REAL_FROZEN_WORKER_REQUIRED` guard. This is a test interception, not a production authorization or source change.

The two durable journal outcomes are distinct:

| Injected boundary | Durable event sequence | Journal SHA-256 | Result |
|---|---|---|---|
| Before reconstruction phase | `ATTEMPT_RESERVED`, `WORKER_INVOCATION_CREATED`, `WORKER_REGISTERED`, `WORKER_FAILURE` | `69a42fbe798579ed59732991c1f129d65bbebe8091b3eaa3ae0530cd51733b81` | Actual `reconstruct_once()` raises `REAL_FROZEN_WORKER_REQUIRED` before its reconstruction guards pass. |
| After reconstruction entry marker | Previous events, then `RECONSTRUCTION_ENTERED`, then `WORKER_FAILURE` | `b6418790959bc7fce4cf7ef4b5a792944c3d9da4bdfbf24589f1dad2875bff1f` | The actual method passes worker identity, frozen selection and inventory checks; the test records entry immediately before `governed_mkdir()` and raises before the underlying directory operation. |

Both subprocesses ran with `.venv\Scripts\python.exe`; each imported `zstandard` successfully. The worker PID and Windows process-start value in the journal exactly matched the identity persisted by the actual `attach_worker()` call. The worker, controller, and OS-reported launcher identities were independently recorded and checked. In this managed Windows environment, a direct Python `Popen` child reports an OS parent PID different from the Python caller PID; a separate direct-subprocess check reproduced this behavior. The test records the OS-reported launcher and controller separately and does not assume they are the same identity.

The real controller reconciled both child failures: each subprocess exited through the v103 worker failure path, and the original batch manifest and fixture lease became `FAILED_BLOCKED`. Attempt count remained one, `max_attempts=1`, `retry_dates=[]`, with no publication, accounting, checkpoint entry, or date-owned output directory. No `reconstruct_once()` calculation body beyond the first guarded operation was permitted to run.

Focused Windows validation now passes 31 tests: the 29 phase-journal tests plus these two actual worker CLI cases. The earlier callback-harness tests are not used as evidence for reaching this boundary. Journal files were appended with the implementation's flush/fsync behavior, validated by its hash-chain reader, hashed above, and removed with their isolated fixtures after assertions.

Publication, acceptance, and a subsequent batch transition are not claimed by this rehearsal. The real-path test deliberately stops before the first date-owned directory operation; producing accepted output or crossing batches would require either running historical calculations or replacing the real lifecycle result with synthetic output. Neither is needed to prove this worker-entry boundary, and neither was done here. The earlier fixture-only acceptance/batch tests remain fixture evidence only.

### Prospective event insertion map (design only)

No production insertion was made. If separately approved, the observation points must be implemented at these exact durable boundaries:

| Event | Intended v103 boundary |
|---|---|
| `ATTEMPT_RESERVED` | Immediately after `g.reserve_date()` commits and returns the immutable attempt ID; before controller manifest progress is saved or worker launch begins. |
| `WORKER_INVOCATION_CREATED` | In `fresh_worker()` after the full command/interpreter/source bindings are fixed and immediately before `Popen`; bind controller native identity and exact command hash. |
| `WORKER_REGISTERED` | In `worker()`, immediately after `g.attach_worker()` commits and before lifecycle construction or any date-owned output operation. |
| `RECONSTRUCTION_ENTERED` | In `ProductionRecoveryLifecycle.reconstruct_once()`, after lease, worker identity, frozen selection, inventory, and source preconditions pass, but before the first date-owned directory creation or other reconstruction side effect. The record must be flushed before proceeding. |
| `OUTPUTS_SEALED` | In `accept_production_date()`, after every expected archive and keeper binding is sealed and verified, before reader compatibility validation and publication staging can be accepted. Bind the complete archive inventory digest. |
| `PUBLICATION_INTENT` | After the existing `PROMOTION_PENDING` intent transaction commits and before the atomic promotion operation. |
| `PUBLICATION_COMMITTED` | After the existing publication record reaches `PUBLISHED`; bind the exact acceptance-receipt digest. |
| `PUBLICATION_RECONCILIATION` | During `resume_publication()`, only after receipt, accounting, and checkpoint reconciliation evidence is available and mutually consistent. |
| `ACCEPTED` | After acceptance receipt, accounting, checkpoint, and lease date completion all agree. |
| `WORKER_FAILURE` / `INTERRUPTION` | In the owning process's bounded failure/stop path; use interruption when process termination prevents an ordinary failure record. Missing tail or absent event remains `UNKNOWN_PHASE`. |

These are proposed observation hooks only. A cross-file crash between the production state transaction and phase-journal flush must remain `UNKNOWN_PHASE` unless a future accepted reconciliation contract proves the exact phase. The journal must not project state back into `reserve_date()`, `attach_worker()`, the lease, or manifests.

### Remaining boundaries and preservation status

The actual worker CLI, default `fresh_worker()` subprocess launch, actual lifecycle constructor, worker registration, and the real `reconstruct_once()` boundary are now exercised up to the first date-owned write in fixture mode. The harness still does not use live `state_governance()` admission or live permits, and it does not run the reconstruction calculation, publication, acceptance, or next-batch transition. Production integration remains unauthorized and unqualified. The source mismatch remains:

| File | Gate 536 accepted SHA-256 | Current physical SHA-256 | Qualification |
|---|---|---|---|
| `src/signalforge/runtime/storage_governance_v100.py` | `5d38a1b2025695b96114a032e3c2f7683ce8aac7decbef4f3b6c9262c74eac5e` | `4560c1b6a006f25f80ed61f71af03f4cbe09f496cb46676a5b41735f4592ac2e` | Existing Gate 547 source-amendment evidence covers the narrow prior transition; use the accepted amendment verifier and do not rewrite the Gate 536 pin. |
| `tests/test_production_recovery_execution_v100.py` | `181263ff75e724ee2e33d8d33b08154c6c8952272a50798e8431b6b775dfb595` | `2d3a94d0951be843b6be6f73e55699e2c3532dd98e44fb332ff2cdc608c9cb54` | No accepted byte-exact transition was established; a source/package qualification transition is still required. |

The 21 known `tests/sf_phase_journal_*` directories remain ACL-inaccessible. Their names were enumerated read-only; contents were not inspected, and no ACL, file, or directory mutation was attempted. The focused tests use the dedicated `tests/.phase_journal_fixture_root` and their own uniquely named temporary fixture evidence. The June 26 accepted receipt/checkpoint and June 27 failed attempt/lease evidence were not written by these tests; June 27 remains `FAILED_BLOCKED` / `UNKNOWN_PHASE`. No source pin, production manifest, permit, lease, receipt, checkpoint, or accepted artifact was modified by this harness.

The checkout remains too dirty for a safe focused Git preservation commit: it has 310 changed/untracked paths, including unrelated staged files and untracked dependencies used by the harness. No branch switch, staging, commit, or push was performed. Preserve the journal, focused tests, and report only after the relevant dependency set and existing staged work have been isolated for review.

## Read-only production reconciliation

The focused manifest and admission reads after testing showed:

- Parent `sustain103` and child batch `sustain103_0056` remain `FAILED_BLOCKED`; the active date is June 27, 2023.
- Lease `2b50fecb297b4d40bceb468eda1d5284` remains `FAILED_BLOCKED`.
- June 26 remains in the batch's completed set with receipt SHA-256 `ec5e2b2216b300bbde3203c652eba2e7b3d90cfc2547251134fcbd3f346e657a`; previously accepted checkpoint generation 3 remains the governing accepted boundary.
- June 27 attempt `b6d0a70da88a4888903ee5d6734b9158` remains `FAILED_BLOCKED`, count 1; `max_attempts=1` and `retry_dates=[]` are unchanged.
- The original parent plan SHA-256 remains `b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c`.
- Recorded owner PID 49504 and worker PID 40732 were absent at the read-only process check. The latest compact terminal result remains `SUSTAIN103_BATCH0056_RENEWAL_BLOCKED` with `CONTINUATION_ARGUMENT_BINDING_MISMATCH`, `worker_launched:false`, and `production_executed:false`; the durable failure detail retains the earlier `zstandard` import error.

No production manifest, lease, permit, receipt, checkpoint, source binding, accepted artifact, or historical output was written by this task. The 73 source bindings and accepted date artifacts were not rehashed as part of this focused implementation check.

## Remaining approvals and qualification gates

1. Governance owners must approve the attempt-versus-invocation policy, worker-ledger schema, and reconstruction-entry boundary. Until then, fixture re-entry is not production authority.
2. Evidence governance must separately decide whether any retrospective standard exists. June 27 remains `UNKNOWN_PHASE` unless later evidence satisfies that approved standard; no reclassification is included here.
3. Complete Gate 536 source qualification, including the unresolved test-source mismatch, without editing accepted pins in place.
4. Authorize a production integration design for `attach_worker()`, `reconstruct_once()`, the Windows worker handshake, durable lease/attempt journal, and inherited attempt ledger. This implementation is not that integration.
5. After implementation review, run the full controller-to-worker isolated Windows qualification through real admission and fixture publication, checkpoint, restart-after-publication, and batch-boundary paths. The current tests do not qualify that full chain.
6. Obtain separate live approvals for any case-specific disposition, successor permit issuance, and sustained continuation. June 27 is not currently eligible for disposition.

No workflow-current pointers were advanced. The current accepted workflow record is the separate Stage 15 caller-binding gate; the newer shared terminal result is the blocked sustain103 renewal attempt. This foundation is documented but is not marked accepted in workflow governance.
