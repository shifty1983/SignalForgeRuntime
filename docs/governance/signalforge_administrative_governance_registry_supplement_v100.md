# SignalForge Administrative Governance Registry Supplement v1.0.0

**Status: IMPLEMENTATION CANDIDATE; NOT ADOPTED OR ACTIVE.**

This proposed supplement addresses administrative governance evidence only. It does not amend, replace, or advance the canonical trading workflow. The current `workflow/current` records remain authoritative for trading-stage progress.

## Proposed rule

Non-trading governance decisions may be closed, documented, marked accepted, and advanced in a standalone append-only administrative decision registry. A registry record is authoritative only for the administrative decision and evidence it names. Administrative `ADVANCE` changes only the registry's administrative sequence. It must not write to `workflow/current`, issue permits, modify leases, manifests, source pins, receipts, checkpoints, accepted outputs, or change historical attempt state.

Supported administrative decisions are limited to governance-supplement acceptance, recognition of an already recorded charter adoption, and separately scoped source qualification. Recovery dispositions, retries, permit issuance, production continuation, and phase reassignment are rejected decision types.

## One-time bootstrap

The existing owner-authored charter adoption decision remains byte-for-byte unchanged. Before implementation, the System Owner must separately authorize implementation of this supplement using the adopted charter's owner-decision schema. That bootstrap authorization is an owner decision under the existing charter; it is not acceptance by the not-yet-existing registry.

After implementation and independent validation, the owner makes a separate explicit `POLICY_ACCEPTANCE` decision bound to the supplement and exact implementation hashes. The registry's first acceptance event imports that owner-authored decision and its bootstrap authorization as evidence. The registry does not approve itself.

The registry may then append an `OWNER_DECISION` event with decision type `CHARTER_ADOPTION_RECOGNITION`, referencing the exact existing charter and adoption-record hashes, original decision ID, owner identity, and original `decided_at_utc`. The recognition event has its own actual UTC timestamp. It documents prospective recognition from that point forward and does not rewrite or backdate the original decision.

## Record and storage contract

Each event is canonical JSON with a unique event ID, monotonic sequence, event type, administrative gate ID, decision ID/type where applicable, owner identity and authority, UTC timestamp, scope, evidence path/hash references, authorization-record path and file hash, prior-event hash, and its own canonical SHA-256. Hashes establish integrity and linkage; they do not independently authenticate a human. The owner-authored authorization record is required. Event files are immutable and individually published by same-volume atomic no-replace rename after file flush. A process lock serializes writers. Readers rebuild and verify the full chain; there is no mutable head pointer.

The v1.0.0 event record fields are: `record_type`, `registry_version`, `sequence`, `event_id`, `event_type`, `gate_id`, `decision_id`/`decision_type`/`decision` when applicable, `operation`, `scope_class`, `occurred_at_utc`, `owner_identity`, `stable_owner_identifier`, `authority` (including charter and adoption hashes), `authorization` (repository-relative authorization path, file SHA-256, and embedded record SHA-256), `evidence` (repository-relative path and SHA-256 entries), `previous_record_sha256`, and `record_sha256`. Event-specific authorization class is revalidated during append, full-chain verification, and pending-record recovery: implementation authorization is required for gate lifecycle events; an explicit approved owner decision is required for acceptance and administrative advance; an owner decision event must match its immutable owner authorization exactly. A `REJECT` decision is retained as a decision but cannot be marked accepted or advanced.

The only production registry root, after separate policy acceptance, is `workflow/governance/decision_registry_v100/`. The implementation must reject any production write target outside that root and must reject `workflow/current`. Fixture mode is explicit and restricted to the designated package-local test evidence directory `artifacts/current_run/signalforge_admin_governance_registry_v100/`; the test harness cleans only its own uniquely named fixture evidence there. Importing the module or running tests never creates the production registry.

`CLOSE -> DOCUMENT -> MARK ACCEPTED -> ADVANCE` is represented by `GATE_CLOSED`, `GATE_DOCUMENTED`, `OWNER_DECISION`, `MARK_ACCEPTED`, and `ADVANCE` events, after `GATE_OPENED`. `ADVANCE` accepts only an `ADMIN_...` next-gate identifier and cannot modify trading-stage state. A missing, malformed, corrupt, conflicting, unauthorized, or incomplete journal tail fails closed. Interrupted temporary writes remain non-authoritative; explicit recovery may publish a complete matching pending event, while a partial or conflicting pending event blocks further appends and is preserved for review.

## Adoption boundary

This supplement becomes effective only after the owner has separately accepted it following reproducible validation, an immutable decision record has been appended, and its evidence hashes are recorded in the administrative registry. This proposal and implementation authorization alone do not satisfy acceptance.

The current implementation authorization covers development and isolated tests only. It does not itself create an owner authorization artifact, append to the canonical registry, adopt this supplement, or activate registry writes. Before any production registry operation, the accepted supplement must define and approve the owner-authored authorization record encoding, and the owner must provide a separate decision record bound to the exact validated supplement and implementation hashes. This module does not sign owner identity; an authorized owner record and reviewable provenance remain required.

The existing Stage 15 pointer and all accepted workflow evidence remain unchanged. Gate 536 source qualification remains a separate owner decision after the administrative registry is accepted. No recovery, permit, retry, reconstruction, or production authority is granted.
