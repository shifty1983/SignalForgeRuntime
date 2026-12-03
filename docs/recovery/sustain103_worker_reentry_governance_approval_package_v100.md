# sustain103 worker re-entry and continuation governance decision package v100

**Status: PROPOSED FOR GOVERNANCE DECISION. NOT AN APPROVED POLICY, SOURCE QUALIFICATION, IMPLEMENTATION AUTHORIZATION, PERMIT, OR LIVE EXECUTION AUTHORIZATION.**

## Decision requested

Approve or reject the prospective policy in Section 2, decide whether any retrospective evidence standard should exist under Section 4, and direct the bounded qualification and implementation gates in Sections 6–8. Approval of this document alone must not change a lease, attempt, permit, accepted result, source pin, or production state.

### Recommended decisions

1. **Approve the prospective historical-attempt / worker-invocation distinction**, with the limits in Section 2. A worker process may be re-entered under the same reserved historical attempt only after an immutable, separately authorized disposition and complete durable proof that reconstruction was not entered.
2. **Do not approve June 27 re-entry on the evidence currently established.** Keep the attempt `UNKNOWN_PHASE`. Reconsideration requires additional, contemporaneous, independently verifiable evidence meeting an explicitly approved retrospective standard; do not manufacture a phase event.
3. **Reject replacement continuation as a means of resetting attempt accounting.** Permit a new continuation identity only if it inherits the original date-attempt ledger and the governing controller enforces that ledger across runs, leases, and batches.
4. **Keep Gate 536 qualification blocked** until both source mismatches have passed an accepted source-qualification transition. Do not edit the accepted package pins in place.
5. Authorize implementation only after policy approval. Live disposition, successor permit issuance, and sustained continuation remain separate later approvals.

## Case record and immutable boundaries

The decision concerns the June 27, 2023 failure in continuation `sustain103`, batch `sustain103_0056`, lease `2b50fecb297b4d40bceb468eda1d5284`, attempt `b6d0a70da88a4888903ee5d6734b9158`.

- June 26 is `COMPLETE_ACCEPTED`, checkpoint generation 3, receipt SHA-256 `ec5e2b2216b300bbde3203c652eba2e7b3d90cfc2547251134fcbd3f346e657a`.
- June 27 is `FAILED_BLOCKED`, attempt count 1, `max_attempts=1`, `retry_dates=[]`; parent, batch, and lease are `FAILED_BLOCKED`.
- Worker registration occurred. The recorded worker identity is no longer live. The reported `ModuleNotFoundError: No module named 'zstandard'` occurred during lifecycle construction before the inspected `reconstruct_once()` call, but no durable phase journal binds the historical order to the exact executed source and executable.
- The child result says `worker_launched:false`, which conflicts with the registered worker row. No June 27 reconstruction outputs, scratch, publication, accounting, or checkpoint entry were found. Those absences corroborate the early-failure account; they do not prove non-entry.
- The original parent plan SHA-256 is `b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c`. Its 73 source bindings and all accepted-date evidence must remain unchanged.
- An earlier renewal is pinned to older source and cannot authorize corrected code.

The facts above are the bounded case basis, not a live readiness assertion. Any future operator action must revalidate the underlying records, ownership, capacity, permit, source hashes, and accepted checkpoint at execution time.

## 1. Existing contract behavior requiring a decision

The current storage/attempt model does not express multiple worker invocations under one reserved date attempt:

- `attach_worker()` requires an empty worker list. It does not retain a separate append-only invocation ledger.
- `reserve_date()` allocates a new attempt identity and increments the per-date attempt count. A repeated reservation requires the existing retry controls, including remaining attempt allowance and membership in `retry_dates`.
- The June 27 record already uses its one allowed attempt. Creating another reservation or a new run with a fresh attempt counter would evade the current limit.
- The failed parent cannot advance through ordinary continuation while `FAILED_BLOCKED`; existing failed-state dispositions are scoped to their qualified cases and do not authorize this transition.

The required policy decision is whether a new process that performs no historical reconstruction is a new **worker invocation** within the original **historical attempt**, or a forbidden retry. Current contracts do not authorize that distinction. The proposed amendment below is prospective and effective only after explicit approval and implementation acceptance.

## 2. Proposed permanent policy text for approval

> **Historical attempt and worker invocation.** A historical attempt is the immutable, date-specific reservation identified by its `attempt_id`, attempt count, parent-plan lineage, batch, lease, and permit. A worker invocation is an append-only process execution associated with that reservation. `max_attempts` and `retry_dates` govern historical attempt reservations and retain their existing values and semantics. A separately authorized pre-reconstruction re-entry may create one successor worker invocation under the same reservation only when an integrity-verified durable phase journal proves that `RECONSTRUCTION_ENTERED` was not committed and every other eligibility condition is satisfied. Such re-entry does not allocate a new historical attempt, increment or reset the attempt count, or act as a retry. It does not authorize `reserve_date(retry=True)`, a new reservation, a second attempt ID, or execution after reconstruction entry. A failure of the successor invocation requires a new governance decision; automatic or repeated re-entry is prohibited.
>
> **Evidence and phase boundary.** The worker must durably append and flush `RECONSTRUCTION_ENTERED` immediately before the first reconstruction side effect. The worker must not create date output directories, declare outputs, load side-effecting reconstruction components, or call a historical engine before that marker commits. Missing, invalid, reordered, conflicting, or unbound phase evidence is `UNKNOWN_PHASE`. `UNKNOWN_PHASE` blocks re-entry. Absence of files, a short exception string, inspected current source order, or operator intent alone is never proof of non-entry.
>
> **Registration and process identity.** Every invocation, failure, stop event, and native process identity is retained append-only. There is one active-worker projection per lease, but prior invocation rows are never replaced or erased. A successor process may start work only after it completes a durable registration handshake bound to the same attempt and an approved disposition. PID identity includes process start identity to detect PID reuse. A prior worker must be proven exited; a conflicting owner blocks.
>
> **Disposition and authority.** Re-entry requires a separately approved immutable disposition bound to the policy digest, case evidence, original attempt and lease, plan and batch plans, source-binding digest, permit, accepted checkpoint, capacity decision, prior worker and stop evidence, and exact successor source/interpreter hashes. Disposition authorizes only the specified pre-reconstruction worker invocation. Permit issuance and sustained production continuation require distinct authorizations. No sidecar or permit gains authority by inference or by being accepted for a different lease, batch, source version, or operation.

### Effect on attempt limits

Under this proposed wording, the June 27 count remains 1, `max_attempts` remains 1, and `retry_dates` remains empty. The original attempt ID remains unchanged. A qualifying worker invocation is separately counted in the invocation ledger, not in the historical attempt counter. The amendment must not be implemented by resetting counters, inserting a retry date, creating a new attempt ID, or starting a new run with an uninitialized per-date counter. Only one disposition-authorized successor invocation is proposed; another failure blocks for a fresh decision.

If the authorized attempt-policy owner concludes that existing `max_attempts=1` necessarily means one process invocation rather than one historical reservation, the proposed exception must be rejected or the governing attempt policy formally amended before implementation. Engineering must not decide this interpretation silently.

## 3. Prospective lifecycle and durable records

### Phase events

For each date attempt, a hash-linked append-only journal records ordered events bound to the original plan, batch plan, lease, date, attempt ID/count, permit digest, source-binding digest, accepted checkpoint, controller identity, and invocation identity:

1. `ATTEMPT_RESERVED`
2. `INVOCATION_AUTHORIZED` (only after disposition)
3. `WORKER_REGISTERED`
4. `RECONSTRUCTION_ENTERED`
5. `PARTIAL_EXECUTION` (optional descriptive progress; never used to infer entry)
6. `OUTPUTS_SEALED`
7. `PUBLICATION_INTENT`
8. `PUBLICATION_COMMITTED`
9. `ACCEPTED`

Failures, stop receipts, process exits, and recovery decisions are appended as events without moving the phase cursor backward. `ACCEPTED` is recorded only when publication, accounting, acceptance receipt, and checkpoint agree.

### Append-only worker-invocation record

Each invocation record must include at minimum:

- schema and sequence; unique `invocation_id`; prior-event digest;
- continuation/run, batch, lease, date, attempt ID and unchanged attempt count;
- invocation ordinal and disposition receipt digest;
- controller PID plus native start identity;
- worker PID plus native start identity, parent identity, executable path/hash, interpreter identity, argv/command digest, and worker/source hashes;
- authorized permit digest/scope/expiry and source-binding digest;
- start, exit, and stop evidence references; result/failure classification;
- canonical record digest and previous-record digest.

The invocation ledger records every attempt to start a process, including a process that fails before completing registration. A child startup handshake must prevent lifecycle work until its actual PID/start identity and executable/source binding have been durably registered. An unregistered or ambiguous process is a conflict, not permission to start another.

### Allowed state transitions

| Transition | Durable requirement | Interruption rule |
|---|---|---|
| `FAILED_BLOCKED` → `REENTRY_CANDIDATE` | Read-only snapshot; complete phase and evidence verification; no mutation | Recompute from current state; candidate is not authority |
| candidate → `DISPOSITION_INTENT` | Explicit disposition authorization; unique operation ID; immutable intent binds all evidence and policy digests | Preserve intent; resume only the same operation if all bound inputs still match |
| intent → `REENTRY_AUTHORIZED` | Under governance lock/CAS, recheck owners, permit, capacity, hashes, and checkpoint; append immutable commit receipt and invocation authorization | Before commit, no projection change; after commit, idempotently materialize projections from the committed journal; never create a second ordinal |
| authorized → `WORKER_REGISTERED` | Child handshake; append process identity before lifecycle work; exclusive active-worker slot | If launch/registration outcome is ambiguous, block and reconcile the exact process identity; never launch a replacement speculatively |
| registered → `RECONSTRUCTION_ENTERED` | Append and durably flush the write-ahead marker immediately before first side effect | Marker committed means reconstruction began, even if no output exists; absent/corrupt journal is `UNKNOWN_PHASE` |
| entered → sealed → publication → accepted | Existing reconstruction, archive-integrity, publication, accounting, receipt, and checkpoint transactions | Use existing stage-specific resume/reconciliation; no worker re-entry under this contract |

The journal/receipt is authoritative; mutable parent, batch, lease, and active-worker fields are projections. Use the existing governance transaction lock and consistent snapshot contract, compare-and-swap expected digests, canonical serialization, durable atomic replacement, and idempotent operation IDs. A crash before disposition commit leaves only a preserved intent; a crash after commit rolls projections forward from the same receipt. Never delete or rewrite historical failure evidence. Do not weaken storage floors, reservations, permit checks, retirement-aware reads, native identity checks, or publication integrity.

### Fail-closed conditions

Block on unknown/corrupt/out-of-order phase evidence; reconstruction-entry or later phase; any scratch, registered/physical output, sealed archive, publication intent, accounting, receipt, or accepted result for the target attempt; unsupported failure class; live or conflicting owner; PID reuse not resolved by start identity; inconsistent registration; changed attempt/plan/lease/source/permit/checkpoint; expired authority; insufficient capacity; concurrent disposition; or exhausted/changed attempt policy. Existing output-reuse and publication-only recovery must use their existing contracts and are not converted into worker re-entry.

## 4. June 27 legacy evidence decision

### Recommendation

**Do not authorize June 27 re-entry on the established evidence. Keep it `UNKNOWN_PHASE` and `FAILED_BLOCKED`.** The prospective journal rule cannot be applied retroactively.

The inspected call order and import error support a pre-reconstruction explanation, but the historical executable/source identity is not bound by the worker registration. The stop record is a wrapped summary rather than a full source-bound traceback; the child summary and lease worker row conflict; and there is no durable phase marker. The absence of outputs does not close those gaps.

### Evidence that could be submitted for a separate retrospective review

Reconsideration would require an evidence package, not a new marker, containing contemporaneous independently retained records that jointly establish:

1. exact child executable/interpreter and loaded worker source hashes at the failed invocation, tied to the registered PID and process start identity;
2. exact command/parent-child launch chain and a complete exception traceback showing failure before reconstruction entry;
3. an independently timestamped process/OS or supervisor record reconciling the worker-registration row with `worker_launched:false` and proving process exit;
4. the exact historical lifecycle source and an independently verifiable call-order proof that no reconstruction side effect precedes the failing import;
5. complete governed inventory of scratch, declared/physical artifacts, publication, accounting, and checkpoint, tied to the same attempt and taken without altering evidence;
6. a formally approved retrospective evidence standard naming admissible records, trust roots, conflict-resolution rules, and the required confidence threshold.

If any item is unavailable, non-contemporaneous, mutable without provenance, contradictory, or unable to bind the exact attempt, the disposition remains denied. Even a qualifying evidence package requires a separate authorized legacy decision; it does not self-authorize re-entry.

## 5. Replacement-continuation semantics

A replacement continuation may be a new orchestration identity, but it must not be a new attempt-accounting universe.

- Import the verified accepted prefix by receipt, accounting, checkpoint, date/grain, and production provenance. Accepted dates remain immutable and are skipped; they are never reconstructed to make a new run convenient.
- Carry forward a lineage ledger for every date: all attempt IDs/counts, max-attempt policy, retry authorization, failure/stop evidence, outputs, and acceptance state. New plans and leases reference the immutable lineage digest.
- Admission checks cumulative per-date attempts across parent runs, child batches, and leases. A new lease cannot reset the June 27 count. With count 1, max 1, and no retry date, June 27 remains blocked unless the approved same-attempt rule is satisfied or attempt policy is formally amended by its owner.
- A new plan may bind the same unchanged historical intent and accepted-prefix digest; it must have a new plan/run identity and separately qualified current source bindings. It must not replace the original plan or claim the old plan hash for different content.
- New leases and batch permits are required for a new continuation. Each permit has exact date/batch/source/controller scope and expiry. No existing renewal is extended by inference. A new batch returns to standard v103 admission and its own permit.
- If June 27 cannot be lawfully resolved, a continuation may not claim completion of the historical calendar by skipping the gap. Processing later dates while leaving the gap is permitted only if a separately approved contract explicitly allows noncontiguous execution and the resulting record does not assert a completed prefix/calendar; no such authority is established here.

**Decision requested:** approve these semantics as a policy requirement for any replacement-continuation feature. Until cross-run attempt inheritance exists and is tested, replacement continuation is not an approved workaround.

## 6. Gate 536 source qualification

The accepted Gate 536 package pins and current bytes differ:

| File | Accepted package SHA-256 | Current physical SHA-256 | Required treatment |
|---|---|---|---|
| `src/signalforge/runtime/storage_governance_v100.py` | `5d38a1b2025695b96114a032e3c2f7683ce8aac7decbef4f3b6c9262c74eac5e` | `4560c1b6a006f25f80ed61f71af03f4cbe09f496cb46676a5b41735f4592ac2e` | Use the existing exact amendment verifier and original-byte snapshot from Gate 547. Its supported scope is the documented single transaction-load compatibility guard. Verify the exact patch; do not bless arbitrary differences or rewrite Gate 536. |
| `tests/test_production_recovery_execution_v100.py` | `181263ff75e724ee2e33d8d33b08154c6c8952272a50798e8431b6b775dfb595` | `2d3a94d0951be843b6be6f73e55699e2c3532dd98e44fb332ff2cdc608c9cb54` | No accepted byte-exact transition for this mismatch is established. Preserve both hashes and obtain a source/package qualification that reviews the actual diff, test intent and results, then accepts a new package/source transition. Do not change the pin merely to pass qualification. |

Qualification must attest the reviewed source set, dependencies, tests, and exact transition scope. Until accepted, Gate 536 provenance is not clean for production recovery approval. This package does not amend source pins or qualify either source itself.

## 7. Finite implementation and qualification plan

Each step closes and is accepted before the next begins.

1. **Policy decision:** record decisions on Section 2, Section 5, and whether to define any retrospective evidence standard. Name accountable storage-governance, historical-recovery, attempt-policy, and evidence-governance owners. Publish the approved contract version and digest.
2. **Source qualification:** resolve both Gate 536 mismatches through the applicable accepted transition processes. Verify exact source and test hashes and package dependencies. Preserve the historical package and pins.
3. **Implementation authorization:** approve an exact file list, migration/projection behavior, transaction records, test scope, source hashes, and rollback/forward-recovery behavior. No live recovery is included.
4. **Bounded implementation:** add the phase journal, append-only invocation ledger, same-reservation disposition transaction, inherited attempt-lineage enforcement, and successor authorization bindings. Do not change Stage 02–13 calculations or ordinary permit admission semantics.
5. **Focused negative tests:** verify wrong attempt/lease/plan/source/permit/checkpoint, altered evidence, expired authority, insufficient capacity, unsupported failure, output presence, unknown phase, active owner, PID reuse, concurrent takeover, duplicate authorization, retry-policy drift, and failure after each durable boundary all fail closed and preserve evidence.
6. **Windows end-to-end fixture rehearsal:** run actual controller and worker subprocesses with the repository `.venv`; verify interpreter/dependency imports, PID plus start identity, parent-child binding, early import failure before the entry marker, failure after the entry marker, and handshake interruption. Exercise authorized same-attempt re-entry only in fixtures; carry one fixture date through sealing, publication, accounting, receipt, checkpoint, then cross a fixture batch boundary and prove the next batch uses ordinary v103 admission and its own permit. No live historical reconstruction is allowed in this qualification.
7. **Integrity comparison:** prove byte/hash identity of the original plan, 73 source bindings, accepted receipts/checkpoint, existing permits/renewals, failure/stop evidence, and storage reservations before and after tests. Tests must operate on isolated fixture roots.
8. **Read-only live readiness review:** independently revalidate exact production identities, current permit and expiry, capacity/floors/reservations, process ownership, source hashes, accepted prefix, lineage ledger, and recovery eligibility. A clean test run does not imply live readiness.
9. **Separate live authorization gates:** obtain, in order, explicit approval for a specific disposition (only if eligible), successor permit issuance, and sustained continuation. Each names exact operation, identities, hashes, scope, expiry, and operator. Stop on any changed evidence.

No step includes Stage 14, performance recomputation, broad reconstruction, or replay of accepted dates.

## 8. Windows qualification matrix

All cases use disposable fixture state and the actual PowerShell → v103 controller → worker subprocess chain. No case uses live manifests, leases, permits, or accepted artifacts.

| Case | Required result |
|---|---|
| `.venv` worker imports required dependency and handshake completes | Registered identity matches child PID and native start identity; source/interpreter hashes match grant |
| Import fails before `RECONSTRUCTION_ENTERED` | Durable failure and stop evidence; no reconstruction side effect; eligible candidate only after separately authorized disposition |
| Failure after `RECONSTRUCTION_ENTERED` | Ineligible for this re-entry policy even if output inventory is empty |
| Crash before/after journal flush | Before committed entry, recover only by verifying full journal and disposition; after committed entry, treat as reconstruction entered |
| Child exits between OS creation and registration handshake | No lifecycle work; reconcile exact child identity; ambiguous state blocks |
| PID reused with different start identity | Old identity is not treated as live owner; new owner conflicts are detected; no takeover by PID alone |
| Concurrent disposition or owner | One transaction wins; other blocks without a second ordinal or mutation |
| Crash before disposition commit / after commit | Before: same intent can be revalidated; after: idempotently return same receipt and materialize projections; never duplicate worker invocation |
| Output, scratch, sealed artifact, publication, accounting, receipt, or checkpoint exists | Candidate rejected; route to the applicable existing stage recovery, not worker re-entry |
| Wrong plan, batch, lease, source, permit, checkpoint, operator, or expiry | Reject before mutation |
| Success and accepted fixture date | Same attempt ID/count; append invocation record; receipt/accounting/checkpoint agree |
| Fixture batch boundary | Successor authority ends exactly at its bound batch; later batch requires ordinary v103 permit admission |
| Replacement run fixture | Accepted prefix is reused; inherited failed-attempt count is enforced; a new lease cannot reset it |

Acceptance requires deterministic repeatability, interruption recovery, immutable evidence preservation, focused compile/tests, and a full review of the staged source diff. Passing this matrix authorizes no live action.

## 9. Explicit approval language

Each approval must be recorded by the named governance owner against the final SHA-256 of this package and the exact policy/source artifacts it approves. A blank or proposed statement is not approval.

### A. Policy approval — storage-governance, historical-recovery, and attempt-policy owners

> We approve the prospective policy in Sections 2, 3, and 5 of `sustain103_worker_reentry_governance_approval_package_v100.md`, digest `[package SHA-256]`, effective contract `[version/digest]`. We affirm that `max_attempts` and `retry_dates` retain their numeric values and existing retry semantics; a qualifying pre-reconstruction process invocation is represented separately from the immutable historical attempt. We approve the append-only invocation/phase records, one-active-worker projection, cross-run attempt-lineage enforcement, fail-closed conditions, and finite transition limits stated here. This approval does not classify June 27, authorize a disposition, qualify source code, issue a permit, or authorize production execution.

### B. Legacy-evidence standard decision — evidence-governance owner

Choose and record exactly one:

- **No retrospective exception:** legacy attempts without contemporaneous phase journals remain `UNKNOWN_PHASE` and are not eligible for re-entry; or
- **Defined retrospective standard:** approve the exact admissible evidence classes, trust roots, binding requirements, conflict rules, threshold, and reviewer independence as a separately versioned contract. The standard does not itself find June 27 eligible.

> We approve the selected retrospective evidence policy `[decision and contract digest]`. No phase marker may be backdated or manufactured. June 27 remains ineligible unless a later case-specific review demonstrates every requirement and issues a separately authorized disposition.

### C. Source qualification — production qualification owner

> We accept source transition `[qualification artifact and digest]` for the exact Gate 536 storage-governance and test-source mismatches listed in Section 6. We reviewed the original and current bytes, exact diffs, dependencies, and validation results. This decision preserves the original Gate 536 package and pins as historical evidence and binds the accepted successor source set `[digest]`. No live recovery authority is granted.

### D. Implementation approval — designated engineering and governance owners

> We authorize implementation of the finite plan in Section 7, steps 3–7, for source set `[reviewed file list and hashes]` under policy `[accepted contract digest]`. Scope excludes live disposition, permit issuance, continuation, historical reconstruction, accepted-date replay, Stage 14, and performance recomputation. Any required policy or source transition not listed as accepted is a stop condition.

### E. Case-specific disposition authorization — authorized recovery owner

> After reviewing the current read-only evidence snapshot `[digest]`, I authorize disposition operation `[unique operation ID]` for continuation/batch/lease/date/attempt `[exact identities]`, bound to plan, source, permit, checkpoint, and policy digests `[digests]`, solely for the stated pre-reconstruction worker invocation. I confirm no conflicting owner, outputs, publication, accounting, acceptance, or changed evidence exists. This grant authorizes no permit issuance or sustained continuation.

For June 27, this authorization must **not** be signed unless the approved retrospective standard exists and all of its requirements have been independently demonstrated. On the present case record, the recommended decision is **deny / remain UNKNOWN_PHASE**.

### F. Successor permit issuance authorization — permit authority

> I separately authorize issuance of successor authorization `[operation ID]` for the exact disposition receipt, corrected source set, plan lineage, lease/attempt, dates, capacity decision, and expiry `[values/digests]`. It authorizes only the stated worker/recovery scope. It does not authorize any broader batch, later dates, retry, or production continuation unless explicitly listed and approved.

### G. Sustained continuation authorization — production operator and authority owner

> I separately authorize sustained continuation `[operation ID]` under the validated v103 controller, plan/lineage, lease and permit `[identities/digests]`, beginning at the verified next unaccepted date. Accepted dates are to be reused, never reconstructed. Later batches require their own standard v103 admission and permits. Stage 14 and performance recomputation are excluded.

## 10. Risks and stop conditions

Primary risks are accidental attempt-limit bypass through a new run/lease; misclassification of a legacy unknown phase; duplicate or orphaned workers across a crash; accepting code different from the code actually executed; partial output being misrouted through a pre-execution path; and successor authority extending beyond its approved batch. The controls above address these with inherited attempt ledgers, no retroactive markers, a worker handshake, immutable append-only journals, exact hash binding, stage-specific recovery, and batch-limited permits.

Stop and return to governance if evidence changes, hashes differ, Gate 536 qualification is incomplete, a permit expires or has the wrong scope, capacity/floor checks fail, ownership is ambiguous, the attempt ledger cannot be inherited, or any test depends on live state.

## 11. Decision summary

- **Prospective policy:** recommended for approval, not yet effective.
- **June 27:** `UNKNOWN_PHASE`; not eligible on established evidence; no live disposition authorized.
- **Replacement continuation:** not an approved workaround today. It may be considered only after inherited attempt accounting and source qualification are implemented and accepted; it cannot reset June 27's exhausted attempt.
- **Gate 536:** blocked pending accepted qualification of both exact source mismatches.
- **Implementation:** not authorized until policy and source qualification gates close.
- **Live disposition, permit issuance, and sustained continuation:** separate approvals remain mandatory.
- **Production state:** this document changes no production state and grants no authority.

**Recommended package status: READY_FOR_GOVERNANCE_APPROVAL; BLOCKED for implementation and all live recovery.**
