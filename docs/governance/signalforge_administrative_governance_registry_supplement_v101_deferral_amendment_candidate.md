# SignalForge Administrative Registry Deferral Amendment v1.1.0 (Candidate)

**Status: OWNER ACCEPTANCE REQUIRED. NOT ADOPTED, ACTIVE, OR AUTHORITY TO DEFER.**

This narrow amendment supplements the accepted Administrative Governance Registry Supplement v1.0.0. It does not alter the accepted trading workflow, production authority, source qualification, permits, leases, historical attempts, or the immutable events already recorded in the administrative registry.

## Sole added disposition

The sole System Owner may explicitly defer the one currently active administrative gate `ADMIN_OBSERVATION_ONLY_JOURNAL_POLICY_REVIEW_V100` so the separately named `ADMIN_SUSTAIN103_JUNE27_EXCEPTION_POLICY_ACCEPTANCE_V100` gate can be opened. Deferral is a scheduling disposition only. It records the policy as `DEFERRED_NOT_ACCEPTED`; it is not `MARK_ACCEPTED`, policy acceptance, policy activation, or production authorization.

The only permitted suffix for this deferral is:

1. Existing `GATE_OPENED` for the active gate, then `GATE_CLOSED`.
2. `GATE_DOCUMENTED`.
3. `OWNER_DECISION` with decision `DEFER` and decision type `ADMIN_GATE_DEFERRAL`.
4. `MARK_DEFERRED`, recording status `DEFERRED_NOT_ACCEPTED`.
5. `ADVANCE` with decision `DEFER`, targeting exactly `ADMIN_SUSTAIN103_JUNE27_EXCEPTION_POLICY_ACCEPTANCE_V100`.

No `MARK_ACCEPTED` event is emitted. The prior gate remains in the hash chain as deferred and unaccepted. A later review must be a separately authorized, append-only administrative action; this amendment does not silently reopen, accept, or activate that policy.

## Required decision bindings

The immutable owner decision must bind all of:

- Adopted owner identity and charter authority.
- Exact accepted registry sequence and head hash (`18` and `1d48249cb7ad34e4c6d505291ad9dbe1403e33b9a8512194422aabb93d4d1bbd` at candidate preparation).
- Exact active gate and sole successor gate above.
- A non-empty reason for deferral.
- Original policy identity: observation-only phase journal review, its exact contract path/hash, and status `UNACCEPTED_INACTIVE`.
- A concrete future reconsideration condition.
- Explicit `phase_journal_activation=false`, `production_authority=false`, and no permit, lease, retry, recovery, or reconstruction authority.

The registry must reject stale heads, wrong owner or charter, all other source/target gates, empty rationale or reconsideration condition, arbitrary `ADMIN_*` targets, repeated/conflicting decisions, altered evidence, and any attempt to treat the deferred gate as accepted.

## Append-only and interruption rules

The successor verifier must validate events 1–18 using the accepted v1.0.0 verifier, confirm their physical bytes are unchanged, then validate the v1.1.0 suffix. Each event is canonical JSON, hash-linked to the previous record, written through a same-volume no-replace atomic publication after file flush and `fsync`, under the existing cross-process writer exclusion semantics. Interrupted complete pending records may be idempotently recovered only when their bytes match the owner-authorized expected event; partial, corrupt, conflicting, or unknown pending files fail closed and remain for review.

The initial implementation is fixture-only. No production activation occurs until this amendment and exact successor implementation have separate explicit owner acceptance and source qualification. Production registry writes require a later separate owner-authorized operation.

## Explicitly unchanged

This amendment does not accept the observation-only journal policy, activate journal hooks, create a June 27 exceptional-attempt decision, create or change a lease or permit, change `FAILED_BLOCKED / UNKNOWN_PHASE`, change attempt count or retry policy, alter any accepted date, change `workflow/current`, or authorize historical reconstruction, publication, continuation, or Stage 14.
