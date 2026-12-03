# sustain103 Prospective Phase-Journal Observation Contract

**Status: PROPOSED FOR GOVERNANCE APPROVAL. NOT ACCEPTED. NOT AUTHORIZED FOR PRODUCTION IMPLEMENTATION OR ACTIVATION.**

This contract is limited to prospective observation of ordinary v103 date execution. It grants no recovery, retry, worker-reentry, replacement-continuation, permit, or historical-execution authority. It does not classify legacy attempts.

## 1. Scope and protected state

The journal records lifecycle evidence for a newly admitted execution. Existing lease, attempt, permit, manifest, publication, accounting, checkpoint, and acceptance-receipt records remain authoritative. Journal events may describe those records; they may not create, override, repair, or reverse them.

No journal is attached retroactively to an existing attempt. In particular, June 27, 2023 remains `FAILED_BLOCKED / UNKNOWN_PHASE`; an absent output, current source order, process exit, or new journal cannot establish a historical phase. June 26 remains `COMPLETE_ACCEPTED`, checkpoint generation 3, with receipt SHA-256 `ec5e2b2216b300bbde3203c652eba2e7b3d90cfc2547251134fcbd3f346e657a`.

The current read-only admission-state check found lease `2b50fecb297b4d40bceb468eda1d5284` in `FAILED_BLOCKED`, no active date, June 26 accepted with one attempt and June 27 failed with one attempt. June 26 accounting records checkpoint generation 3 and the receipt hash above; the physical receipt hash matches. June 27 remains attempt `b6d0a70da88a4888903ee5d6734b9158`, count 1, `max_attempts=1`, `retry_dates=[]`. Recorded owner PID 49504 and worker PID 40732 were absent at inspection. The stop records and registered worker identity remain present. No live record was changed.

The accepted workflow pointers still identify Gate 501 and `EXECUTE_CORRECTED_D_PLUS_1_STAGE15_REPLAY_V101`; the shared compact terminal result reports a blocked sustain103 renewal attempt with `worker_launched:false` and `production_executed:false`. These are not reconciled as one accepted workflow transition. This proposal changes neither pointer.

## 2. Proposed journal format and binding

Use a new, additive journal module and schema; retain the current fixture schema unchanged:

- Module: `src/signalforge/runtime/historical_execution_phase_journal_v101.py`.
- Schema identifier: `signalforge.historical_execution_phase_event.v101`.
- Encoding: canonical UTF-8 JSON Lines; one complete newline-terminated event per append.
- Integrity: monotonically increasing sequence, unique event ID, SHA-256 over canonical event body, and previous-event SHA-256.
- Writer: one authorized controller/worker at a time, serialized by a Windows inter-process lock; every event records writer PID plus OS process-start identity.
- Identity: record controller identity, worker identity, and worker parent identity as observed by the OS. `fresh_worker()` is a controller function, not an invented intermediate process.

The immutable run binding contains continuation ID, batch ID, lease ID, decision date, attempt ID/count, `max_attempts`, `retry_dates`, parent and batch plan hashes, permit hash, source-binding digest, checkpoint generation at admission, policy digest, journal schema, controller source hash, lifecycle source hash, worker/interpreter hashes, and the exact v103 runtime command hash. The reservation-intent record may precede creation of `attempt_id`; the committed reservation event binds the ID returned by the unchanged `reserve_date()` call. All later records repeat or cryptographically reference the full binding.

Exact implementation hashes cannot be set before the implementation exists. The source-qualification package must freeze and approve the actual hashes of every changed file, dependency, interpreter, test, and test fixture before an implementation result can be accepted. Wildcards, floating references, and claims that historical pins were updated are prohibited.

## 3. Storage ownership and durability

The journal is run-owned required evidence. Its bounded byte allowance must be reserved and included in governed capacity before the run starts. Creation and append use the existing storage-governance ownership and native-file identity checks; an unmanaged path, unregistered file, or capacity shortfall blocks admission. The journal is immutable after run completion and is retained with the accepted evidence. No cleanup path may delete it.

Provision the journal file through a governed durable-create operation before date execution; verify its native file identity and binding before writing events. For every append, write one canonical record while holding the exclusive lock, flush the Python stream, call and validate the Windows durable-flush operation on the same native file handle, then release the lock. The implementation must prove on supported Windows/NTFS that a returned append survives process termination and that the pre-provisioned file identity is stable. `flush()` alone is insufficient. The existing fixture use of `os.fsync` is not, by itself, accepted proof of production durability.

On a partial line, invalid encoding, sequence/hash mismatch, duplicate ID with different content, unsupported schema, lock/identity ambiguity, or failed durable flush: preserve all bytes, mark observation unavailable, and stop before the next date-owned operation. Never truncate, rewrite, or append past a damaged tail. A valid authoritative production state may be read to diagnose the boundary, but cannot be projected from a corrupt journal. Existing v103 safe-stop behavior applies; no new state reset or recovery privilege is introduced.

## 4. Ordered prospective event contract

The production schema accepts only this ordinary execution order. It contains no re-entry authorization event.

1. `RUN_BOUND`: journal pre-provisioning and immutable plan/permit/source context verified.
2. `ATTEMPT_RESERVATION_INTENT`: durable intent, date, and expected policy context written before calling `reserve_date()`.
3. `ATTEMPT_RESERVED`: after the unchanged transaction returns; bind the returned attempt ID/count. This event must commit before saving controller progress or launching a worker.
4. `WORKER_INVOCATION_CREATED`: durable command, interpreter, code hashes, invocation ID, and controller identity written before `Popen`.
5. `WORKER_REGISTERED`: immediately after unchanged `attach_worker()` commits and before lifecycle construction; bind independently observed child and parent PID/start identities.
6. `RECONSTRUCTION_ENTERED`: after existing lease, worker, selection, inventory, and source checks pass; durably commit immediately before the first date-owned side effect, `governed_mkdir()`.
7. `OUTPUTS_SEALED`: after all expected archive records and keepers have exact verified identity/content/authority; include the complete archive-inventory digest.
8. `PUBLICATION_INTENT`: before entering the existing publication operation.
9. `PUBLICATION_COMMITTED`: after the existing publication transaction returns and its published receipt, accounting, and checkpoint references are verified.
10. `ACCEPTED`: after the unchanged `finish_date()` and final receipt/accounting/checkpoint/lease cross-check all agree.

`WORKER_FAILURE` and `INTERRUPTION` are append-only terminal observations; they never move a phase backward. A failure before event 6 is explicitly pre-entry only if all preceding events and the exact invocation identity validate. A failure after event 6 is reconstruction-entered even if no output exists. Missing, unknown, conflicting, or invalid evidence is `UNKNOWN_PHASE`.

`PUBLICATION_RECONCILIATION` may be appended only when the existing publication intent, publication receipt, accounting entry, acceptance receipt, checkpoint, and lease state agree exactly. It records observed existing state; it does not invoke publication, alter the checkpoint, or accept a date.

## 5. Failure and interruption transitions

- Failure to append `ATTEMPT_RESERVATION_INTENT` prevents `reserve_date()`.
- Failure to append `ATTEMPT_RESERVED` after the reservation transaction prevents worker launch. Preserve the attempt and follow existing safe-stop behavior; no attempt reset or retry is allowed.
- Failure before `Popen` prevents launch. Once `Popen` has occurred, the worker may perform only its existing preflight and registration work until `WORKER_REGISTERED` is durably recorded.
- Failure to append `WORKER_REGISTERED` stops the worker before lifecycle construction. Keep the lease registration; never clear it or launch a replacement worker.
- Failure to append `RECONSTRUCTION_ENTERED` prevents `governed_mkdir()` and every later reconstruction side effect.
- Failure after `RECONSTRUCTION_ENTERED` is never reclassified as pre-entry.
- Failure to append `OUTPUTS_SEALED` prevents reader validation/publication from advancing.
- Failure to append `PUBLICATION_INTENT` prevents entry to the publication operation.
- Failure after publication but before `PUBLICATION_COMMITTED` blocks the next date until read-only evidence agrees and the narrowly defined reconciliation event is durably appended. It never reruns reconstruction.
- Failure to append `ACCEPTED` blocks the next date. An exact already-accepted date may be reconciled from authoritative records; it is never reconstructed again.
- Any journal corruption or ambiguous crash boundary blocks execution. This observation contract creates no resume, retry, disposition, re-entry, or replacement-continuation path.

The journal does not change `reserve_date()`, `attach_worker()`, `reconstruct_once()`, publication, acceptance, `max_attempts`, `retry_dates`, or lease transition rules. It does not permit a second worker invocation for an attempt. It does not create a second historical attempt, reset a count, or permit skipped dates.

## 6. Exact proposed source scope

The bounded hook implementation may change only:

1. `tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v100.py` — controller reservation/invocation/acceptance observations.
2. `tools/workflow/historical_replay/production_storage_governed_recovery_lifecycle_v100.py` — registration, reconstruction-entry, output-seal, and publication observations.
3. Add `src/signalforge/runtime/historical_execution_phase_journal_v101.py` — production schema, ownership, serialization, and Windows flush behavior.
4. Add focused journal and original-v103 integration tests under `tests/`.

Do not change `storage_governance_v100.py`, the original production calculation core, accepted plan/permit/lease/manifest/receipt/checkpoint data, or the fixture-only v100 journal. If review finds that a listed hook cannot meet the event order without changing an existing transaction or attempt rule, stop and return for governance review; do not expand the file scope silently.

## 7. Qualification and acceptance criteria

Before implementation authorization:

- Resolve Gate 536 test-source provenance as described in Section 8.
- Accept this observation-only contract by the accountable storage-governance, historical-replay, and evidence-governance owners.
- Approve the exact changed-file list, bounded journal storage allocation, schema, Windows durability method, failure policy, and exact source hashes once implementation exists.

The isolated Windows qualification must use the correct repository `.venv` interpreter and the original v103 controller, worker CLI, `ProductionVolumeGovernance`, lifecycle constructor, publication, acceptance, accounting, checkpoint, and `finish_date()` code. It must use a test-only deterministic producer seam after `RECONSTRUCTION_ENTERED`, with no Stage 02-13 calculation or live historical data. The seam must be inaccessible in production mode and cannot satisfy production qualification by itself.

The finite test matrix must prove:

- actual controller -> `fresh_worker()` -> Windows worker process identity and registration;
- injected failure immediately before and after `RECONSTRUCTION_ENTERED` yields different durable phases;
- journal write/flush failures block the next side effect;
- torn tail, corruption, replay, duplicate event, concurrent append, PID reuse, wrong source/permit/lease binding, and conflicting ownership fail closed;
- actual storage sealing, publication, accepted receipt, accounting, checkpoint generation, cleanup and date completion execute using isolated fixtures;
- an interrupted publication reconciles from authoritative existing records without reconstruction;
- after one fixture batch closes, the original controller admits a second fixture batch under its own permit/lease and new journal binding;
- all dates accepted in the first batch are skipped by exact receipt/checkpoint verification, not reconstructed;
- before/after hashes prove production plans, leases, permits, checkpoints, receipts and accepted outputs were not touched.

Acceptance requires the complete test report, compile/static checks, `git diff --check`, Windows flush/identity evidence, exact source-set manifest and digest, independent review of the source transition, and a read-only production preservation report. Fixture success alone cannot authorize activation.

## 8. Gate 536 and Gate 547 source qualification

Gate 536 `package_manifest_v100.json` and `protected_before.json` pin:

| File | Accepted SHA-256 | Current SHA-256 | Finding |
|---|---|---|---|
| `src/signalforge/runtime/storage_governance_v100.py` | `5d38a1b2025695b96114a032e3c2f7683ce8aac7decbef4f3b6c9262c74eac5e` | `4560c1b6a006f25f80ed61f71af03f4cbe09f496cb46676a5b41735f4592ac2e` | Exact Gate 547 amendment verification is available. |
| `tests/test_production_recovery_execution_v100.py` | `181263ff75e724ee2e33d8d33b08154c6c8952272a50798e8431b6b775dfb595` | `2d3a94d0951be843b6be6f73e55699e2c3532dd98e44fb332ff2cdc608c9cb54` | Historical source bytes/diff not recovered; qualification blocked. |

The accepted Gate 536 package contains the test hash and test-result JSON, not a copy of the test source. `git log --all -- tests/test_production_recovery_execution_v100.py` has no source history; the current test file is untracked. Therefore its changes cannot be classified as assertion, fixture, governance-expectation, or test-infrastructure-only changes. Do not claim equivalence. The minimum resolution is either (a) recover the exact accepted bytes and verify the stated SHA, then review the byte diff, or (b) use the existing successor source/package qualification process to independently review the current bytes, test intent/results, dependencies, and accepted successor source set. Preserve both Gate 536 hashes and package unchanged.

The Gate 547 verifier was run read-only and passed. It verified original source SHA `5d38a1b2025695b96114a032e3c2f7683ce8aac7decbef4f3b6c9262c74eac5e`, current amended SHA `4560c1b6a006f25f80ed61f71af03f4cbe09f496cb46676a5b41735f4592ac2e`, and exact scope: one transaction-load compatibility guard. This does not qualify the mismatched test file or authorize phase hooks.

## 9. Approval language and bounded next gates

**Policy acceptance:**

> We approve `sustain103_observation_only_phase_journal_approval_contract_v100.md`, SHA-256 `[digest]`, as a prospective observation-only contract. It does not authorize retries, worker re-entry, replacement continuation, retrospective classification, permit issuance, disposition, reconstruction, or execution. Existing lease, attempt, publication, accounting, checkpoint, and acceptance authority remains unchanged.

**Source qualification acceptance:**

> We accept successor source package `[artifact and digest]` for the exact Gate 536 test-source transition after reviewing the current source, its evidence, dependencies, and validation. This preserves Gate 536's original source identity as historical evidence and does not imply byte equivalence.

**Implementation authorization:**

> We authorize implementation of the exact four-file scope in Section 6 under the accepted policy digest and qualified predecessor source set. This authorizes isolated implementation and Windows qualification only. Production activation and all historical execution remain separately unauthorized.

Finite sequence: (1) recover or successor-qualify the Gate 536 test source; (2) obtain policy acceptance for this document; (3) authorize and implement only the listed hooks/schema/tests; (4) close and accept the isolated full-lifecycle Windows qualification; (5) submit a separate activation request for a new, independently qualified production execution. Do not advance or update workflow pointers until each gate is closed, documented, and accepted.

**Current disposition:** `BLOCKED_FOR_PRODUCTION_HOOK_IMPLEMENTATION`. Gate 536 test-source qualification is unresolved; this contract is not accepted; production implementation and activation are not authorized.
