# Pre-reconstruction worker re-entry contract proposal (v100)

**Status: DRAFT FOR GOVERNANCE REVIEW. NOT AN ACCEPTED WORKFLOW CONTRACT.**

This proposal describes a reusable, narrowly scoped transition for a worker that
was registered to a date reservation but failed before entering historical
reconstruction. It does not authorize a live transition. Approval by the
storage-governance and historical-recovery owners, followed by a separately
bound implementation and permit, is required before any re-entry can occur.

## June 27 case under review

- Continuation: `sustain103`; batch: `sustain103_0056`.
- Lease: `2b50fecb297b4d40bceb468eda1d5284`.
- Date: `2023-06-27`.
- Reserved attempt: `b6d0a70da88a4888903ee5d6734b9158`, count `1`.
- Current policy: `max_attempts=1`, `retry_dates=[]`.
- Failure: `ModuleNotFoundError: No module named 'zstandard'` while constructing
  the governed lifecycle, after `attach_worker()` and before
  `reconstruct_once()`.
- Parent, batch, and lease are `FAILED_BLOCKED`. One worker identity remains in
  the failed lease record; its recorded PID/start identity is no longer live.
- No June 27 attempt directory, registered artifacts, publication, accounting,
  or checkpoint entry is present. This absence corroborates the failure
  boundary but does not prove it by itself.
- June 26 remains accepted at checkpoint generation 3, receipt
  `ec5e2b2216b300bbde3203c652eba2e7b3d90cfc2547251134fcbd3f346e657a`.
- The original plan remains SHA-256
  `b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c`.

The source call order and recorded import failure place the reported error
before the `reconstruct_once()` call in the inspected implementation. This is
strong forensic evidence, but it is not sufficient for automated re-entry:
the current lifecycle did not write a durable phase journal; the stop record
contains a wrapped exception summary rather than a traceback/phase receipt;
the nested child result says `worker_launched:false` while the lease records a
registered worker; and the prior renewal is pinned to older source. The
current source call order cannot by itself prove which exact source bytes the
historical child executed. No contrary evidence of reconstruction outputs was
found, but output absence is corroboration only. A governance-approved legacy
evidence rule must decide whether the bound permit/source record, stop receipt,
and import exception jointly establish non-entry. Until then, June 27 is
`UNKNOWN_PHASE` for authorization and **not eligible for automated re-entry**.

## Lifecycle phases

Every date attempt must use monotonic, append-only events bound to the original
plan, batch plan, lease, date, attempt ID, permit digest, source-binding digest,
and current accepted checkpoint:

1. `ATTEMPT_RESERVED` - the existing reservation and attempt count are fixed.
2. `WORKER_REGISTERED` - record native PID plus process start identity,
   executable path and hash, parent identity, command binding, and worker code
   hash.
3. `RECONSTRUCTION_ENTERED` - durably append and flush this event immediately
   before the first reconstruction side effect. The worker must fail closed if
   it cannot persist the event.
4. `PARTIAL_EXECUTION` - reconstruction entered; work may be incomplete.
5. `OUTPUTS_SEALED` - all required worker archives have native identities and
   exact stored/decoded hashes, bound to the attempt.
6. `PUBLICATION_INTENT` - publication transaction has begun under its existing
   authorization and atomicity rules.
7. `PUBLICATION_COMMITTED` - publication commit is durable and binds the
   publication receipt.
8. `ACCEPTED` - publication, accounting, acceptance receipt, and checkpoint
   agree.

The phase journal is prospective. Its append-only records must be hash chained,
sequence numbered, fsynced, and bound to attempt and worker identity. The
`RECONSTRUCTION_ENTERED` event must be durably committed before the first
reconstruction side effect (including output-directory creation, artifact
declaration, loading reconstruction code, or invoking a historical engine).
Failure to persist that event prevents entry. `OUTPUTS_SEALED` records each
archive identity, stored/decoded hash, size, producer/configuration binding and
authority. `PUBLICATION_COMMITTED` records commit and receipt digests; the
separate `ACCEPTED` event is written only after publication, accounting,
receipt, and checkpoint agree. Missing, out-of-order, unverifiable, or corrupt
phase evidence means `UNKNOWN_PHASE`; it is never inferred from absent files.
An exception string alone is insufficient.

Retrospective classification is separate. It may not fabricate missing phase
events or claim the prospective guarantee. A legacy attempt can be classified
only under an explicitly approved evidence standard that names the exact
permitted sources, their historical source hashes, corroborating stop/OS
records, and conflicts to reconcile. If that standard cannot bind the exact
executed code and event order, the result remains `UNKNOWN_PHASE`.

## Governance deltas requiring approval

| Proposal | Current contract behavior | Required decision |
|---|---|---|
| Durable lifecycle phase journal | No required worker-registration/reconstruction-entry journal | Approve event schema, trusted writer, fsync/atomicity boundary, and failure behavior |
| Re-entry under existing reservation | `attach_worker()` accepts only an empty worker list; no second registration is supported | Approve append-only worker history plus a single active-worker projection |
| Meaning of attempt count | `reserve_date()` increments the date attempt; retry requires `retry=True`, remaining `max_attempts`, and date in `retry_dates` | Decide whether a new process before reconstruction is a same attempt or a retry/second attempt. Existing code does not settle this policy question |
| Failed-state projection | `FAILED_BLOCKED` requires governed disposition; existing dispositions are scoped to other exact failures | Approve explicit `REENTRY_AUTHORIZED` projection while preserving the original failed attempt as immutable evidence |
| Legacy phase classification | No persisted phase journal for June 27 | Approve or reject the retrospective evidence standard; no implementation may assume approval |
| Corrected source authorization | Existing renewal issuer/source binding is for older code | Require a new immutable successor authorization; old sidecars remain unchanged and unusable for corrected code |

## Proposed governance resolution text (for explicit approval)

The following text is a proposed amendment. It is not effective until each
named governance owner records approval against this document's digest and a
separate implementation authorization is issued.

> **Worker invocation and historical attempt.** For a date reservation, a
> historical attempt is the immutable reservation identified by its existing
> `attempt_id` and attempt count. A worker invocation is one process execution
> attached to that reservation. Only when a hash-linked durable phase journal
> proves that `RECONSTRUCTION_ENTERED` was not committed may governance approve
> an additional worker invocation under the same reservation. Such an
> invocation is not a second historical attempt and is not a retry: it MUST
> preserve the original `attempt_id`, attempt count, `max_attempts`, and
> `retry_dates`, and MUST append a new invocation identity without replacing
> any earlier worker identity, failure, stop receipt, or phase event. This
> exception does not authorize `reserve_date(retry=True)`, a new reservation,
> replay after reconstruction entry, or any output reuse not covered by the
> existing sealed-output contract.
>
> **Evidence and fail-closed boundary.** Re-entry is permitted only when a
> separately authorized, immutable disposition receipt binds a complete,
> valid, ordered, hash-linked phase journal; the original attempt, lease,
> controller and worker identities; exact source/interpreter hashes; stop and
> failure evidence; permit; plan and source bindings; accepted checkpoint; and
> a reconciled artifact/publication/accounting inventory. The journal MUST
> durably commit `RECONSTRUCTION_ENTERED` immediately before the first
> reconstruction side effect. Missing, corrupt, conflicting, unsupported, or
> ambiguous evidence is `UNKNOWN_PHASE` and blocks re-entry. Absence of files
> alone MUST NOT establish non-entry.
>
> **Worker registration.** The current single active worker rule remains.
> Registration history becomes append-only and records every invocation's
> native PID plus process-start identity, executable and code hashes, parent
> identity, command binding, start/exit evidence, and invocation ordinal. A
> new invocation may be attached only by the approved disposition transaction
> after the prior process identity is proven exited and no conflicting owner
> exists. No prior registration may be removed or rewritten.
>
> **Attempt and retry policy.** `max_attempts=1` and `retry_dates=[]` remain
> unchanged. The policy amendment is limited to defining a pre-reconstruction
> worker invocation as continuation of the same attempt reservation. All
> retries after reconstruction entry remain subject to the existing retry
> policy and attempt limits. Implementations MUST NOT achieve re-entry by
> incrementing, resetting, or bypassing the attempt count.
>
> **Legacy records.** Prospective phase-journal guarantees do not apply
> retroactively. A legacy attempt without a journal remains `UNKNOWN_PHASE`
> unless a separately approved retrospective standard enumerates admissible
> contemporaneous records, binds the exact historical executable/source bytes
> and call order, resolves conflicting process/stop evidence, and is met in
> full. No phase marker may be manufactured after the event.

Required approvals: (1) storage-governance owner approves append-only worker
history and the one-active-worker projection; (2) historical-recovery owner
approves the attempt/invocation distinction and phase-journal boundary;
(3) attempt-policy owner approves the limited same-reservation exception while
retaining all numeric limits; and (4) for legacy classification only, the
evidence-governance owner separately approves a retrospective standard. Each
approval must name the document SHA-256, scope, effective version, and
signatory identity. An implementation PR or operator preference is not an
approval.

## Proposed phase-journal record schema

Each event is immutable canonical JSON and contains at least:

```json
{
  "schema": "signalforge.worker_phase_event.v1",
  "sequence": 4,
  "event_id": "uuid",
  "event_type": "RECONSTRUCTION_ENTERED",
  "utc": "RFC3339 timestamp",
  "continuation_id": "sustain103",
  "batch_id": "sustain103_0056",
  "lease_id": "2b50fecb297b4d40bceb468eda1d5284",
  "decision_date": "2023-06-27",
  "attempt_id": "b6d0a70da88a4888903ee5d6734b9158",
  "attempt_count": 1,
  "invocation_id": "uuid",
  "invocation_ordinal": 1,
  "worker_process_identity": {"pid": 0, "start_identity": "native-id"},
  "controller_process_identity": {"pid": 0, "start_identity": "native-id"},
  "executable_sha256": "sha256",
  "worker_source_sha256": "sha256",
  "plan_sha256": "sha256",
  "batch_plan_sha256": "sha256",
  "source_bindings_sha256": "sha256",
  "permit_sha256": "sha256",
  "accepted_checkpoint_generation": 3,
  "previous_event_sha256": "sha256-or-genesis",
  "payload": {},
  "event_sha256": "canonical-event-digest"
}
```

The writer uses one transaction/lock, exclusive sequence allocation, durable
flush, and native atomic append semantics. Hash chaining covers the canonical
record without `event_sha256`. Event ordering is strict:
`ATTEMPT_RESERVED` -> `WORKER_REGISTERED` -> zero or more
`WORKER_EXIT_CONFIRMED` / `WORKER_INVOCATION_AUTHORIZED` / new
`WORKER_REGISTERED` cycles -> `RECONSTRUCTION_ENTERED` ->
`PARTIAL_EXECUTION` -> `OUTPUTS_SEALED` -> `PUBLICATION_INTENT` ->
`PUBLICATION_COMMITTED` -> `ACCEPTED`. A failure event may be appended at any
phase but cannot move the phase cursor backward. A re-entry authorization is
allowed only before `RECONSTRUCTION_ENTERED` and only for the same attempt.

The attempt record remains the historical-attempt projection. A separate
append-only invocation ledger records process executions. `attach_worker()`
must be amended only after approval: the ordinary path continues to require an
empty worker list; a separate disposition-gated API may append a new worker
history row only when the active slot is empty, previous PID/start identities
are exited, and an immutable disposition receipt authorizes the exact
invocation ordinal. `reconstruct_once()` must require the current active
invocation identity and a durable `RECONSTRUCTION_ENTERED` event written
immediately before any output directory creation, artifact declaration, code
loading with side effects, or engine call.

## Allowed transitions and crash recovery

| From -> to | Required durable action | Recovery after interruption |
|---|---|---|
| `FAILED_BLOCKED` -> `REENTRY_CANDIDATE` | Read-only evidence snapshot; no state mutation | Recompute candidate from current evidence |
| `REENTRY_CANDIDATE` -> `DISPOSITION_INTENT` | Explicit disposition grant; immutable intent binds snapshot and contract digest | Resume same operation ID only if every bound digest and owner check still matches; otherwise preserve intent and block |
| `DISPOSITION_INTENT` -> `REENTRY_AUTHORIZED` | Revalidate inside governance transaction; append receipt and invocation-ledger authorization; preserve old FAILED records | If transaction did not commit, retry same intent; if commit did, return identical receipt; never allocate another ordinal |
| `REENTRY_AUTHORIZED` -> `WORKER_REGISTERED` | Separate successor permit validated; append new native process identity under exclusive active slot | Stale process identities are checked by PID and start identity; conflicting owner blocks; repeated registration for same operation returns existing row |
| `WORKER_REGISTERED` -> `RECONSTRUCTION_ENTERED` | Append+flush journal marker before first reconstruction side effect | If marker absent and full journal integrity is proven, a new invocation requires new explicit disposition; if marker present/corrupt/ambiguous, no re-entry |
| `RECONSTRUCTION_ENTERED` -> `PARTIAL_EXECUTION` -> `OUTPUTS_SEALED` | Existing worker and sealing contracts | No same-reservation re-entry after marker; recover only through existing sealed-output/publication contract or separate approved failure policy |
| `OUTPUTS_SEALED` -> `PUBLICATION_INTENT` -> `PUBLICATION_COMMITTED` -> `ACCEPTED` | Existing publication, accounting, receipt, and checkpoint transactions | Resume only through their existing intent/receipt reconciliation; accepted dates remain immutable |

Failure or crash never erases a worker identity, stop record, attempt ID,
attempt count, event, intent, receipt, or artifact. The active-worker projection
may be cleared only by a transaction that appends verified exit evidence. A
crash after a durable `RECONSTRUCTION_ENTERED` marker is treated as execution
having begun even if no output is found.

## June 27 retrospective evidence decision

Recommendation: **insufficient evidence; remain `UNKNOWN_PHASE`; not eligible
for re-entry under this proposal.** The observed `ModuleNotFoundError` during
lifecycle construction and inspected call order place the reported exception
before `reconstruct_once()` in the inspected source. That is corroborating
evidence, not proof of the historical executed bytes or of every side effect.
The contemporaneous lease records a registered worker, while the child result
reports `worker_launched:false`; this conflict must be resolved from native
process-registration and parent/child records. The recorded worker is now
absent, but historical PID/start identity and exit time do not establish which
source bytes the child ran. The stop record contains a wrapped summary rather
than a complete, source-bound traceback. No phase journal exists, and no
June 27 output, scratch, publication, accounting, or checkpoint entry was
found. Those absences corroborate but cannot prove non-entry. No retrospective
standard with exact admissible sources has been approved. Therefore no
currently available evidence package meets a separately approved standard;
June 27 is ineligible even if the prospective rule is later approved.

Evidence classification:

- Independently recorded: lease worker-registration row; attempt ID/count and
  failed states; stop summary; current absence of that registered PID; current
  artifact/publication/accounting/checkpoint inventory; June 26 receipt and
  checkpoint generation 3; original plan digest and source-binding inventory.
- Corroborative only: inspected source call order; reported import exception;
  absence of June 27 outputs.
- Unresolved: exact historical worker executable/source bytes; complete
  traceback and child launch boundary; why child result and lease worker
  registration disagree; durable proof that no reconstruction side effect
  occurred; any retrospective evidence standard authorized for this case.

## Policy and implementation gates

1. **Policy approval gate:** approve or reject each quoted policy clause and
   record all four required owner decisions. No production code changes are
   permitted before this gate closes.
2. **Implementation authorization gate:** approve a scoped implementation
   plan, exact module/source hashes, migration/compatibility behavior, and
   non-live Windows test fixture. Approval does not authorize June 27 recovery.
3. **Legacy evidence gate:** separately decide whether a retrospective
   evidence standard exists and whether June 27 meets it. Current assessment
   is not eligible; no inference from the prospective journal rule is allowed.
4. **Operational authorization gate:** only after accepted implementation,
   separately authorize disposition, successor renewal, and continuation. This
   proposal itself authorizes none of them.

These are governance decisions, not implementation details. Until approved,
the default remains the existing one-worker/one-attempt/retry gate.

Exact current guards requiring a separately approved amendment are in
`src/signalforge/runtime/storage_governance_v100.py`: `attach_worker()` at
lines 383-388 requires `status == RUNNING` and an empty `workers` list before
appending `process_identity()`; `reserve_date()` at lines 390-405 admits a
failed lease only with `retry=True`, checks `attempts < max_attempts` and
`date in retry_dates`, then increments attempts, creates a new attempt ID, and
clears the worker list. In
`tools/workflow/historical_replay/production_storage_governed_recovery_lifecycle_v100.py`,
`reconstruct_once()` at lines 66-74 requires the current process identity to
be registered and distinct from the owner before invoking the bound core.
There is no existing invocation ledger or pre-entry durable phase marker.

## Proposed same-reservation semantics

Re-entry, if separately approved, would resume the *same reserved attempt*. It
would not call `reserve_date`, increment `attempts`, create a new attempt ID,
change `retry_dates`, or raise `max_attempts`. However, whether a second worker
launch under one reservation is actually outside the existing retry policy is
unresolved. The code models the reservation/attempt count, while the policy
also gates retries by date; governance must explicitly define whether a
pre-entry second process is a retry. Until that decision is accepted, same
reservation is not authority to relaunch. Re-entry could be considered only
for a proven `WORKER_REGISTERED` to pre-entry failure boundary. It cannot
apply after `RECONSTRUCTION_ENTERED`.

The first worker registration, process identity, failure record, stop receipt,
attempt identity, and count remain immutable. A re-entry event appends the new
process identity, executable/interpreter hash, parent/controller identity, and
re-entry epoch; it never erases or rewrites the first registration. The active
worker slot remains single-owner. Each previous identity receives an
append-only `WORKER_EXIT_CONFIRMED` event using PID plus start-time identity;
staleness is checked immediately before acquiring the transaction lock and
again inside it. A new identity is admitted atomically under that lock. The
lease's worker-history list is append-only; only the active-worker projection
changes. This data model requires explicit storage-governance approval because
current `attach_worker()` requires an empty worker list and
`reconstruct_once()` checks membership in that list.

## Evidence required before an approved transition

All evidence must be read under the storage-governance transaction/lock and
bound into an immutable disposition receipt:

- Exact original and batch plan hashes, lease ID, permit digest, source map
  digest, date, attempt ID, attempt count, and accepted checkpoint generation.
- Original worker registration and controller/worker PID plus start-time
  identities, with a fresh stale-process check. PID absence without start-time
  identity comparison is not sufficient.
- A complete hash-linked phase journal proving registration occurred and
  `RECONSTRUCTION_ENTERED` did not. The worker must persist the entry marker
  before any reconstruction call, output-directory creation, governed artifact
  declaration, or historical engine invocation.
- Captured child exit status and failure class plus source/interpreter hashes
  identifying the failing boundary. Only explicitly approved infrastructure
  failures qualify; arbitrary exceptions do not.
- Reconciliation of registered artifacts, physical attempt paths, scratch,
  sealed results, publication staging/intents, accounting, receipts, and
  checkpoint. Any existing or ambiguous output blocks re-entry; no deletion or
  cleanup is part of this protocol.
- Exact equality of all accepted receipts, accounting rows, and checkpoints
  before and after disposition; original plan and source bindings remain
  unchanged.
- Current capacity, reserve, floor, permit expiry, retirement-aware state,
  and exclusive controller/worker ownership checks.

For the June 27 legacy attempt, the source order and import failure are known,
but there is no durable pre-reconstruction phase journal in the existing
contract. A governance-approved legacy-evidence rule is required before those
records can authorize re-entry. Until then, classify it `UNKNOWN_PHASE` for
authorization purposes.

## Proposed interfaces and interruption safety

These are interface requirements, not implemented commands. The exact proposed
state sequence is:

`FAILED_BLOCKED` (immutable failure evidence) -> read-only
`REENTRY_CANDIDATE` -> hash-linked `DISPOSITION_INTENT` -> committed
`REENTRY_AUTHORIZED` receipt -> separately issued `SUCCESSOR_AUTHORIZED`
sidecar -> `REENTRY_RUNNING` with the same attempt ID/count and a new worker
epoch -> prospective phase journal -> existing publication/acceptance path.

If interrupted before disposition commit, only the same intent may be resumed
after all bindings still match. If interrupted after commit, rerunning the same
operation returns the same receipt; it must not append another re-entry epoch.
If authorization expires or any input changes, the state remains blocked and
requires fresh governance review, not an automatic retry.

- `inspect_reentry_candidate(...)`: read-only; returns `ELIGIBLE`,
  `INELIGIBLE`, or `UNKNOWN_PHASE`, with evidence digests and reasons.
- `prepare_reentry_disposition(...)`: requires explicit disposition
  authorization and an approved contract digest; writes a hash-linked,
  immutable `INTENT` receipt only after all checks pass.
- `commit_reentry_disposition(...)`: rechecks the same snapshot, process
  identities, evidence digests, permit and capacity inside one transaction;
  appends a disposition commit and new worker slot without changing the
  reservation or attempt count. It writes a separate re-entry projection; it
  does not rewrite the original `FAILED_BLOCKED` attempt/failure record.
- `validate_successor_authorization(...)`: separately validates a successor
  permit bound to the approved contract, corrected launcher hash, original
  permit, plan/batch/lease, attempt, source bindings, accepted checkpoint,
  disposition receipt, scope, and expiry. Existing permit/renewal sidecars stay
  byte-for-byte unchanged and cannot authorize changed source code.

Each write is idempotent by a deterministic operation ID. The disposition
receipt contains the exact original lease/attempt/worker/stop-record digests,
all evidence digests, approved contract digest, operator identity, timestamp,
and the successor process epoch. It is immutable and stored independently of
mutable manifests. An interrupted
`INTENT` is resumed only when every bound input still matches; otherwise it
remains preserved and blocked. No operation deletes evidence. Disposition,
successor permit issuance, and sustained continuation require three separate
operator authorizations. A successor permit cannot extend past its approved
dates or batch; later batches use standard v103 admission and their own permits.

## Fail-closed rules

Block on unknown execution phase; any scratch, artifacts, sealed output,
publication intent, accounting, receipt, or accepted result for the target
attempt; conflicting/live owner; altered/corrupt evidence; changed plan, lease,
permit, source binding, or checkpoint; unsupported failure class; inconsistent
worker registration; expired permit; insufficient capacity; duplicate active
controller; or any attempt count/policy mismatch. No automatic retry or
`FAILED_BLOCKED` reset is permitted.

Specific negative cases include: partial reconstruction or an entry marker;
unknown/missing/corrupt/reordered stop or phase evidence; a live old worker or
controller; PID reuse with different start time; a second/conflicting
registration; any declared or physical output; a mismatched source/interpreter
hash; a source-binding change; permit/lease/checkpoint drift; and attempt count
or retry-policy changes. All fail before mutating the lease, parent, batch, or
attempt projection.

## Required validation before adoption

The approved implementation must have isolated Windows tests using the
repository virtual environment and real subprocess boundaries for:

- registration then failure before reconstruction, including exact PID/start
  identity and `.venv` interpreter/dependency checks;
- failure after the durable reconstruction-entry marker, which must never be
  eligible for same-reservation re-entry;
- missing/corrupt/reordered phase records, altered source hashes, wrong plan,
  lease, permit, date, attempt, and checkpoint;
- existing scratch, registered output, sealed output, publication, accounting,
  or acceptance evidence;
- live owner, PID reuse with a different start identity, and concurrent
  disposition/takeover;
- interruption at each intent/commit boundary and repeated idempotent calls;
- unauthorized disposition, successor renewal, and continuation;
- capacity/floor rejection and expired authorization;
- an isolated full-controller rehearsal through a batch boundary proving the
  successor authorization ends at its exact batch and later batches return to
  standard v103 permit admission.

The rehearsal must use isolated fixture state and must not call Stage 02-13
historical reconstruction. Tests must assert accepted artifacts and source
bindings remain byte-identical. No live June 27 operation is part of testing.

## Current decision

**READY_FOR_POLICY_APPROVAL. BLOCKED for live recovery, implementation, and
June 27 re-entry.** No approved generic worker-reentry governance contract exists;
current storage governance forbids a second attached worker and current
attempt policy forbids a new reservation. June 27 is a plausible
pre-reconstruction infrastructure failure, but it cannot use current
unstarted-attempt disposition, ordinary resume, retry, or the existing
batch-0055 adapter. Call-order and exception evidence support non-entry, but
the durable record lacks a phase journal and full bound traceback, and the
`worker_launched:false` summary conflicts with the registered identity. The
legacy classification standard and attempt/retry distinction remain explicit
policy questions. Do not run a disposition, successor renewal, or continuation
command. No production transition or Windows rehearsal was run because that
would require implementing an unapproved state transition.

Read-only reconciliation for this review still shows parent, batch, lease,
and June 27 attempt `FAILED_BLOCKED`; attempt
`b6d0a70da88a4888903ee5d6734b9158` remains count 1 and the stale registered
worker identity is retained. No June 27 registered artifacts or checkpoint
entry exist. The parent plan hash and 73 source bindings remain present. June
26 accounting and the physical acceptance receipt still agree at checkpoint
generation 3. The latest compact terminal result is
`SUSTAIN103_BATCH0056_RENEWAL_BLOCKED` with
`CONTINUATION_ARGUMENT_BINDING_MISMATCH`, `worker_launched:false`, and
`production_executed:false`; the durable manifests still preserve the earlier
zstandard failure. The read-only checks and isolated tests did not write to the
live lease, permit, manifests, accepted receipts, or checkpoint.

The original batch permit expired on 2026-10-22. The preserved sustained
renewal sidecar expires on 2026-11-21, but its issuer hash does not match the
corrected adapter hash and it cannot be reused for corrected-code execution.
The sidecar remains unchanged. A successor source-bound permit would require
the separately approved transition and authorization described above.

## Test-fixture and source-pin reconciliation

The runner-owned evidence roots are initialized through each test package's
documented `--evidence-root` entry point. Direct imports/pytest collection do
not invoke `main()`, so tests that depend on that package setup must either be
run through the entry point or use a separate test-only fixture; they must not
change the pinned production test source to make its hash pass.

The accepted Gate 536 manifest pins
`src/signalforge/runtime/storage_governance_v100.py` to
`5d38a1b2025695b96114a032e3c2f7683ce8aac7decbef4f3b6c9262c74eac5e`, while
the current file hashes to
`4560c1b6a006f25f80ed61f71af03f4cbe09f496cb46676a5b41735f4592ac2e`.
It pins `tests/test_production_recovery_execution_v100.py` to
`181263ff75e724ee2e33d8d33b08154c6c8952272a50798e8431b6b775dfb595`, while
the current file hashes to
`2d3a94d0951be843b6be6f73e55699e2c3532dd98e44fb332ff2cdc608c9cb54`.
These are real source-byte mismatches against the immutable accepted package;
the available evidence does not authorize calling those pins stale or
updating them. The production qualification correctly fails closed with
`QUALIFIED_PRODUCTION_OWNER_CHANGED:src\\signalforge\\runtime\\storage_governance_v100.py`.

A new isolated regression executes the exact source-pin loop extracted from
`production_configuration_qualification_v100.py` against a fixture pin map:
matching file digests pass, and an altered expected digest raises the exact
`QUALIFIED_PRODUCTION_OWNER_CHANGED` reason. This verifies the guard without
modifying the package manifest, current source, or the assertion. The direct
runner also resolved the prior `EVIDENCE=None` setup path: the production
recovery suite passed 21/21 and the date-owned scratch suite passed 10/10.
Those are storage-governance regression results only; they are not evidence of
worker re-entry approval or a successful full qualification. A separate
accepted-source reconciliation is required before those two production-owner
hashes can be considered aligned. No Windows re-entry rehearsal has been run.

## Concrete validation plan after approval

1. Confirm the fixture-bootstrap repair with direct pytest and the documented
   evidence-root runner; resolve the stale production-owner pin in its own
   authorized gate before claiming the broader controller suite passes.
2. Unit-test the journal hash chain and strict phase ordering, including a
   crash immediately before/after the reconstruction-entry fsync.
3. Run Windows subprocesses through the real `.venv` worker launcher. Verify
   executable path/hash, PID/start identity, parent identity, early import
   failure, and that no `RECONSTRUCTION_ENTERED` marker is recorded.
4. In isolated governed state, apply an approved disposition, launch a
   successor worker epoch against the same attempt ID/count, and require normal
   existing reconstruction/reader/publication gates. Use fixture outputs only;
   assert no Stage 02-13 production engine is invoked.
5. Accept a fixture date through publication, receipt, accounting, and
   checkpoint, then cross one fixture batch boundary. Prove the successor
   sidecar stops at its bound batch and the next batch requires standard v103
   admission and its own permit.
6. Inject interruption at every disposition/renewal/worker/acceptance boundary;
   verify idempotence and immutable receipts. Test all negative cases above.
7. Snapshot accepted June 21/23/26 receipts, checkpoint generation 3, original
   plan, 73 source bindings, existing permits/renewals, and storage reservations
   before/after the rehearsal. Require byte/hash equality.

### Windows subprocess rehearsal matrix (fixture-only)

| Scenario | Expected durable phase / result |
|---|---|
| Launch `.venv` worker; fail dependency import before entry marker | Registered invocation + stop evidence; no `RECONSTRUCTION_ENTERED`; disposition required before same-attempt invocation |
| Crash before phase-journal append flush | No entry can be assumed; journal integrity must be revalidated; absent/corrupt marker is `UNKNOWN_PHASE`, not eligible |
| Crash after `RECONSTRUCTION_ENTERED` flush, before first output | Phase is entered; same-attempt re-entry forbidden even if inventory is empty |
| Crash during reconstruction or with partial output | `PARTIAL_EXECUTION`; ineligible for this contract |
| Crash during disposition intent or commit | Same operation ID resumes or returns same receipt; no duplicate invocation ordinal |
| Concurrent disposition / active old worker / reused PID with changed start identity | Block with no state mutation |
| Corrected worker runs through fixture sealing and publication | Same attempt ID/count; append-only invocation identity; existing receipt/accounting/checkpoint agreement required |
| Cross fixture batch boundary | Successor grant ends at approved batch; next batch uses standard v103 admission and its own permit |

This plan is not authorization to execute any live continuation or historical
reconstruction.
