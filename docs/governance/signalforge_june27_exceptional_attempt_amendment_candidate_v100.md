# SignalForge June 27 Exceptional Attempt Amendment Candidate v1.0.0

**Status: DRAFT FOR OWNER REVIEW. NOT ACCEPTED, QUALIFIED, OR ACTIVE.**

## Purpose and limits

This prospective, one-time amendment candidate defines a separately numbered exceptional historical attempt for the exact June 27, 2023 sustain103 failure. It does not classify the legacy execution phase, authorize a live decision, issue a permit, activate production code, or change any accepted historical record.

If accepted, this must be a versioned prospective successor amendment to the applicable recovery policy/administrative supplement. It must not rewrite the adopted charter, accepted supplement, registry history, or earlier June 27 decisions. A qualified successor registry must be available to record the amendment and subsequent exception decision because the accepted registry currently rejects recovery disposition and retry decision types.

The original attempt remains `FAILED_BLOCKED / UNKNOWN_PHASE`, attempt count 1, `max_attempts=1`, `retry_dates=[]`. The original worker registration, stop records, manifests, lease, plan, source bindings, and receipts remain immutable. No absence-of-output inference may change `UNKNOWN_PHASE`.

## Narrow prospective exception

> For the single legacy failure identified below, the System Owner may authorize exactly one separately numbered exceptional attempt lineage after accepting this amendment and its qualified implementation. The original attempt remains `FAILED_BLOCKED / UNKNOWN_PHASE` with its original identity, ordinary count, `max_attempts`, `retry_dates`, worker registrations, and failure evidence unchanged. The exceptional attempt is a new, explicitly linked lineage and a one-time exception to ordinary attempt admission; it is not a retry, worker re-entry, or retrospective phase classification. No execution is authorized by this clause alone.

After this amendment and its implementation are separately accepted and qualified, the sole System Owner may record one `EXCEPTIONAL_ATTEMPT_AUTHORIZATION` for the exact failed attempt below. It must explicitly disclose that reconstruction entry is unknown and authorize a new attempt ID as a distinct exception lineage. It is neither a normal retry nor same-attempt worker re-entry.

Exact legacy identity:

- Continuation: `sustain103`
- Batch: `sustain103_0056`
- Lease: `2b50fecb297b4d40bceb468eda1d5284`
- Parent plan SHA-256: `b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c`
- Date: `2023-06-27`
- Failed attempt ID: `b6d0a70da88a4888903ee5d6734b9158`
- Failure phase: `UNKNOWN_PHASE`

All other dates, leases, plans, failures, and source sets are ineligible. The original attempt count and retry policy are never edited. The exceptional attempt has a separate ID and lineage sequence explicitly linked to the original attempt. The original ordinary attempt count remains 1, `max_attempts=1`, and `retry_dates=[]`; the new exception is separately reported in historical lineage and is not silently counted as a normal retry. The amendment must explicitly approve this one exception to ordinary attempt admission.

## Required authorization sequence

1. Owner accepts this exact amendment and exact registry/recovery implementation hashes through a successor administrative-registry contract. The current accepted registry v100 rejects recovery dispositions and exceptional-attempt decisions; it cannot record this authorization today.
2. The exact implementation, source bindings, Windows validation, and storage import procedure pass successor source qualification.
3. The owner records a distinct, immutable exception decision naming the exact original attempt, new run/batch/lease identities, source hashes, accepted checkpoint, capacity evidence, permit scope, expiry, and explicit `UNKNOWN_PHASE` disclosure.
4. A separately issued, valid BOUNDED_BATCH permit binds the new run/lease, exact source pins, exception receipt, original plan ancestry, accepted-prefix import, capacity envelope, expiry, and `max_attempts=1`, `retry_dates=[]`.
5. A separate live-continuation authorization is required before the original v103 controller can execute the exceptional run.

No step implies another. Policy acceptance, source qualification, exception authorization, permit issuance, and live execution remain separate decisions.

## State and lineage invariants

- No write to the failed parent, batch, lease, original attempt, worker history, or stop evidence.
- One append-only exception receipt is created by atomic no-replace publication. Exact replay is idempotent; a conflicting receipt blocks.
- The receipt records the original attempt identity/count/state/phase, old permit policy, failure and stop hashes, accepted checkpoint and receipt hashes, exact source bindings, new attempt ID, and new run/lease identifiers.
- The original accepted prefix is reused only after physical acceptance receipts and bundles pass their original validators. A new continuation must import the verified prefix into its own owned root and make its checkpoint/accounting recognize that prefix through a separately qualified controller/storage operation. No reconstruction is run for imported dates.
- The original failed lease is never reopened. The new lease is admitted independently under a new permit. The exception lineage makes the inherited failure visible and prevents the new lease's local attempt counter from being represented as the whole historical attempt count.
- Capacity floor, reserve, retirement-aware storage, ownership, process identity, publication, accounting, checkpoint, and source-pin checks remain mandatory.
- Any conflicting June 27 output, publication/accounting/checkpoint entry, live owner/worker, corrupted evidence, source drift, invalid/expired permit, or insufficient capacity blocks before allocation or execution.
- No general retry, worker-reentry, replacement-continuation, or phase-journal authority is created.

## Current implementation boundary

The candidate helpers are fixture-only. The prefix copy is deliberately written as a `prefix_reference_manifest`, never as a new lease's accepted checkpoint. It does not append to the accepted administrative registry, mutate production storage state, issue permits, create a live lease, or invoke the controller. The accepted registry and controller lack the APIs required to make an exceptional decision and import an accepted prefix safely. They must not be treated as a production-ready recovery path until those successor APIs are separately accepted and qualified.

