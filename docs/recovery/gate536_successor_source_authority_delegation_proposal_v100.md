# Gate 536 successor-source approval authority proposal

**Status: DRAFT FOR AUTHORIZED GOVERNANCE DECISION. NOT AN APPROVED ROLE REGISTRY, DELEGATION, SOURCE ACCEPTANCE, POLICY, OR EXECUTION AUTHORIZATION.**

This document proposes a bounded way to identify approvers for the Gate 536 successor-source decision. It does not designate any person, establish who may issue a delegation, or change accepted workflow state.

## Finding

No accepted authority chain for human approval roles was found in the inspected governance records.

- `workflow/current/workflow_contract.json` defines the workflow acceptance sequence as `CLOSE -> DOCUMENT -> MARK ACCEPTED -> ADVANCE`. Its `accepted_authorities` entries identify FRED, market-price, and normalized options data authorities. They do not name a governance issuer or human approver.
- The current workflow records identify an accepted workflow result and next gate, not an individual empowered to delegate production qualification, recovery policy, source transition, or production execution authority.
- The accepted workflow describes itself as the authoritative tracker. Tracker ownership does not establish a person's authority to approve or delegate.
- The independent Gate 536 review requires an authorized Production Qualification Owner, but it is a recommendation with approval pending. It is not a delegation instrument.
- `sustain103_observation_only_phase_journal_approval_contract_v100.md` and `sustain103_worker_reentry_governance_approval_package_v100.md` require named accountable owners, but both are proposed contracts/packages. Proposed role language does not create those roles.
- GitHub repository ownership, Git author configuration, Windows account identity, possession of artifacts, and ability to edit `workflow/current` are not evidence of governance authority.

The workflow pointers currently agree on accepted result `FULL_RANGE_STAGE15_CALLER_BOUND_TO_ACCEPTED_EXECUTION_DATE_MAPPING_V101` and next gate `EXECUTE_CORRECTED_D_PLUS_1_STAGE15_REPLAY_V101`. The shared terminal compact result contains a sustain103 renewal blocker. The accepted workflow result supersedes that unrelated terminal output for the active workflow pointer; neither record designates an approver. No pointer was changed for this proposal.

## Proposed role registry schema

The first registry must be issued or accepted by an authority whose designation power is already established in an accepted governance instrument. Until that upstream authority is identified and evidenced, keep every entry empty and the registry status `PROPOSED_NOT_EFFECTIVE`.

```json
{
  "record_type": "SIGNALFORGE_GOVERNANCE_ROLE_REGISTRY",
  "record_version": "v100",
  "status": "PROPOSED_NOT_EFFECTIVE",
  "issuer": {
    "identity": null,
    "authority_instrument_path": null,
    "authority_instrument_sha256": null
  },
  "effective_utc": null,
  "roles": [
    {
      "role": "PRODUCTION_QUALIFICATION_OWNER",
      "principal_identity": null,
      "delegation_record_path": null,
      "delegation_record_sha256": null,
      "scope": ["successor source/package qualification decisions explicitly listed in the delegation"],
      "exclusions": ["self-approval of authored source", "production execution", "permit issuance", "recovery disposition", "policy approval"]
    },
    {
      "role": "RECOVERY_POLICY_OWNER",
      "principal_identity": null,
      "delegation_record_path": null,
      "delegation_record_sha256": null,
      "scope": ["recovery-policy decisions explicitly listed in the delegation"],
      "exclusions": ["source acceptance", "production execution", "permit issuance", "case disposition unless separately delegated"]
    },
    {
      "role": "IMPLEMENTATION_AUTHORIZER",
      "principal_identity": null,
      "delegation_record_path": null,
      "delegation_record_sha256": null,
      "scope": ["bounded implementation and isolated validation explicitly listed in the delegation"],
      "exclusions": ["self-acceptance of source qualification", "production activation", "live execution"]
    },
    {
      "role": "PRODUCTION_EXECUTION_AUTHORIZER",
      "principal_identity": null,
      "delegation_record_path": null,
      "delegation_record_sha256": null,
      "scope": ["specific production operation, plan, source set, permit, lease, and time window explicitly listed in the authorization"],
      "exclusions": ["standing authority inferred from source acceptance or implementation approval"]
    }
  ]
}
```

This is a proposal, not proof that the repository's current policy authorizes the roles or the named issuer. The upstream governance decision must establish that authority first. A production qualification delegation does not imply recovery-policy, implementation, permit, disposition, or execution authority.

## Proposed immutable delegation record

Create a separate, append-only delegation record only after the issuer's authority to delegate is established by an accepted instrument. Never fill the following template based on repository, operating-system, or Git access alone.

```json
{
  "record_type": "SIGNALFORGE_GOVERNANCE_ROLE_DELEGATION",
  "record_version": "v100",
  "status": "DRAFT_NOT_EFFECTIVE",
  "delegation_id": null,
  "issuer_identity": null,
  "issuer_authority_instrument": {
    "path": null,
    "sha256": null
  },
  "delegate_identity": null,
  "role": null,
  "scope": [],
  "explicit_exclusions": [],
  "effective_utc": null,
  "expires_utc": null,
  "revocation_record": null,
  "subdelegation_allowed": false,
  "approval_evidence": {
    "path": null,
    "sha256": null
  },
  "record_sha256": null
}
```

Effective records should be write-once, hash-bound, retained as workflow evidence, and superseded only by a new record. The issuer must identify the accepted instrument granting delegation power; the delegate's name and role; exact scope; exclusions; effective and expiry times in UTC; and durable decision evidence. This proposed schema does not itself create those requirements as accepted policy.

## Separation of decisions

Keep these decisions distinct, consistent with the source-review and recovery proposal documents:

1. **Technical implementation:** authoring or changing code does not qualify its source or authorize execution.
2. **Independent review:** a review recommendation is evidence for an owner; it is not owner acceptance.
3. **Successor source qualification:** a Production Qualification Owner may accept only the exact package/source transition within their recorded delegation.
4. **Recovery policy:** the observation-only phase-journal policy remains a separate proposed, unaccepted decision. Source acceptance cannot approve it.
5. **Implementation authorization:** requires its own bounded decision from the authorized engineering/governance roles.
6. **Live execution:** requires separate operation-specific authorization. No source, policy, or implementation decision grants it.

No person should approve their own technical source transition where an independent review is required. No role receives authority outside its explicit, hash-bound scope. No source acceptance may alter the original Gate 536 pins or claim equivalence to unavailable historical test bytes.

## Exact authority-establishment language

An authorized governance issuer, after citing the accepted instrument that grants the issuer designation power, may issue this bounded delegation:

> Under accepted governance instrument `[path and SHA-256]`, which grants me authority to designate this role, I designate `[full operator identity]` as the SignalForge Production Qualification Owner effective `[UTC timestamp]` through `[UTC expiry or explicit term]`. The delegation is limited to reviewing and accepting or rejecting successor source/package transitions that are individually identified by artifact path and SHA-256. It does not authorize self-approval of authored code, recovery-policy approval, implementation authorization, permits, dispositions, production activation, or live execution. It cannot be subdelegated. The immutable delegation record is `[path and SHA-256]`.

If the issuer cannot cite an accepted authority instrument granting this power, stop: no delegation is effective. Do not treat this proposed text as an authorization or infer the missing issuer.

## Gate 536 decision text after valid delegation

The candidate ZIP was independently verified as:

- Path: `artifacts/current_run/gate536_test_source_successor_candidate_2d3a94d0_v1.zip`
- SHA-256: `203a60bc84da4de8efbf4ae5531b34f52154034b788a746ca9739c0f44572b85`
- Prepared successor record: `artifacts/current_run/gate536_test_source_successor_acceptance_v100/successor_source_qualification_record_v100.json`
- Prepared record payload SHA-256: `aaf11ac1eabb4f2f13e0d500e1ebe9a3731ccc4223971515ca1ef1959e886747`

The authorized owner must choose one decision and preserve it as a separate immutable record bound to the exact digests above.

**Accept:**

> I accept successor source package `artifacts/current_run/gate536_test_source_successor_candidate_2d3a94d0_v1.zip`, SHA-256 `203a60bc84da4de8efbf4ae5531b34f52154034b788a746ca9739c0f44572b85`, and candidate record payload SHA-256 `aaf11ac1eabb4f2f13e0d500e1ebe9a3731ccc4223971515ca1ef1959e886747`, for successor qualification of the current Gate 536 test source and its exact 12-file dependency set. I reviewed the independent recommendation and validation evidence. This preserves the original Gate 536 accepted test pin `181263ff75e724ee2e33d8d33b08154c6c8952272a50798e8431b6b775dfb595` as historical evidence. The original test bytes were not recovered; I make no byte-equivalence or historical behavioral-equivalence claim. This decision grants no recovery, policy, implementation, permit, activation, reconstruction, continuation, or Stage 14 authority.

**Reject:**

> I reject successor source package `artifacts/current_run/gate536_test_source_successor_candidate_2d3a94d0_v1.zip`, SHA-256 `203a60bc84da4de8efbf4ae5531b34f52154034b788a746ca9739c0f44572b85`, and candidate record payload SHA-256 `aaf11ac1eabb4f2f13e0d500e1ebe9a3731ccc4223971515ca1ef1959e886747`. The original Gate 536 pin remains unchanged. Rationale: `[specific reasons]`. No replacement qualification or production authority is granted.

Both decision forms must also record the approver identity, role, delegation-record path/digest, decision time UTC, rationale, and durable approval-evidence digest/reference. A recommendation or blank template is not a decision.

## Operator procedure and stop point

1. An authorized governance issuer first provides the accepted authority instrument and a signed/recorded delegation identifying the issuer and named Production Qualification Owner. Preserve both as immutable evidence.
2. Verify that the delegation is effective, unexpired, unrevoked, and scoped to source qualification. Do not infer authority from local account or repository access.
3. Submit the existing candidate record and exact package ZIP digest to that named owner. The current repository records provide the general workflow `CLOSE -> DOCUMENT -> MARK ACCEPTED -> ADVANCE`; no dedicated successor-acceptance CLI or authorization flag was found.
4. The owner creates an immutable accept/reject decision record bound to the ZIP and candidate-record digests. The authorized workflow maintainer then closes, documents, and marks only this source-transition gate accepted through the established workflow process, preserving the historical Gate 536 manifest and pin.
5. Do not advance to observation-only hook implementation until its separate policy approval and implementation authorization gates have been satisfied. Do not execute production based on this source decision.

**Current status:** no accepted delegation issuer or named owner was found. The candidate may be presented as evidence in a governance request, but it cannot yet be submitted to a repository-recorded authorized decision maker. The next gate is to establish the root governance authority and its delegation power, then issue a named, bounded, immutable designation. This document itself does neither.
