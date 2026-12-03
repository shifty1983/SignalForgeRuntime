# SignalForgeRuntime single-owner governance charter v100

**Status: PROPOSED FOR EXPLICIT OWNER ADOPTION. NOT ADOPTED.**

## 1. Purpose and authority

SignalForgeRuntime has one human System Owner. After this charter is explicitly adopted in a durable record, that owner holds final governance authority for the project and may act in the capacities Production Qualification Owner, Recovery Policy Owner, implementation authorizer, and Production Operator. These are decision scopes held by the same person, not separate human approvers or external delegates.

The charter takes effect only at its recorded adoption time. It does not retroactively approve any source, policy, implementation, recovery, permit, production run, or historical event. Repository ownership, operating-system identity, Git configuration, possession of files, or invoking Codex does not adopt this charter or authorize a decision.

Codex and other automation may produce validation results and a separate technical review pass. Those results are evidence checks. They do not decide, authorize, adopt, or accept anything. The System Owner must inspect the evidence and record an explicit decision.

## 2. Decision boundaries

Every decision is explicit, scoped, and separately recorded. Approval of one type never implies another.

1. **Source qualification** accepts or rejects one exact source/package transition by digest.
2. **Policy acceptance** accepts or rejects one exact governance contract by digest.
3. **Implementation authorization** permits one bounded code change and validation scope.
4. **Recovery disposition** authorizes only a named, evidence-bound recovery transition.
5. **Permit issuance** authorizes only the operations, dates, source set, lease, capacity envelope, and expiry written in that permit.
6. **Live production continuation** authorizes one exact continuation operation and remains distinct from source acceptance, policy acceptance, disposition, and permit issuance.

The System Owner may approve multiple scopes but must create a separate record for each decision. A bundled or inferred approval is invalid. Unspecified scope is denied.

## 3. Protected state and prohibitions

This charter does not change or weaken accepted source bindings, plans, manifests, permits, leases, receipts, checkpoints, attempt counts, retry policy, capacity reservations, storage floors, publication/accounting rules, or accepted historical outputs. Existing evidence remains immutable; corrections use new append-only records. No accepted date may be reconstructed because of this charter.

Failed historical attempts are not retroactively approved, reclassified, reset, or rewritten. In particular, June 27, 2023 remains `FAILED_BLOCKED / UNKNOWN_PHASE`, with attempt count 1, `max_attempts=1`, and `retry_dates=[]`. This charter grants no worker re-entry, retry, replacement-continuation privilege, or authority to alter that state.

The observation-only phase-journal policy is a separate proposed policy decision. Adopting this charter does not accept that policy or authorize its implementation or activation.

## 4. Validation and independent evidence checks

Before the owner records source or implementation acceptance:

- Run the exact reproducible validation commands from the qualified package with the repository-approved interpreter. Preserve command, interpreter identity/version, exit status, and machine-readable output.
- Verify candidate, manifest, payload, dependency, and evidence digests independently.
- Run a separate technical review pass against the exact source/evidence hashes. Record the review result and digest separately from the test result. The pass may be automated or Codex-assisted; it is not an approval authority.
- Reconcile any failure or hash discrepancy before decision. Missing, irreproducible, stale, or conflicting evidence blocks acceptance.

An approval is not inferred from a passing test, review recommendation, silence, elapsed time, command invocation, or a prior decision with different hashes or scope.

## 5. Immutable decision record

Each decision is a separate JSON record in the gate's package-specific `artifacts/current_run/<gate>/` evidence directory. It is created once, never edited in place, and bound by its own SHA-256. A correction, rejection, supersession, or revocation creates a new record referencing the prior record. No record is stored in the shared terminal-output files.

Minimum schema:

```json
{
  "record_type": "SIGNALFORGE_OWNER_GOVERNANCE_DECISION",
  "record_version": "v100",
  "decision_id": "<unique immutable ID>",
  "decision_type": "SOURCE_QUALIFICATION | POLICY_ACCEPTANCE | IMPLEMENTATION_AUTHORIZATION | RECOVERY_DISPOSITION | PERMIT_ISSUANCE | LIVE_PRODUCTION_CONTINUATION | CHARTER_ADOPTION",
  "decision": "APPROVE | REJECT",
  "owner": {
    "full_identity": "<owner supplied identity>",
    "authority": "SYSTEM_OWNER under adopted charter SHA-256 <digest>"
  },
  "decided_at_utc": "<RFC3339 UTC timestamp>",
  "scope": {
    "operation": "<one decision only>",
    "artifact_paths": [],
    "source_sha256": {},
    "evidence": [{"path": "<artifact>", "sha256": "<digest>"}],
    "limits_and_exclusions": []
  },
  "validation": {
    "commands": [],
    "interpreter": "<path and version>",
    "automated_result_sha256": "<digest>",
    "separate_technical_review_sha256": "<digest>"
  },
  "rationale": "<explicit reason>",
  "supersedes_decision_id": null,
  "record_sha256": "<canonical record digest>"
}
```

The actual adoption record also binds this charter's path and SHA-256, states that adoption is prospective, and records the owner's explicit identity attestation. The decision record must never be populated or signed by an automated agent on the owner's behalf. Decision-specific fields must bind the exact plan, lease, permit, checkpoint, dates, capacity, and source identities wherever applicable.

## 6. Explicit owner approval and rejection

The owner chooses exactly one decision and records it using the schema above.

**Adopt this charter:**

> I, `[full human identity and owner identifier]`, explicitly adopt `docs/recovery/signalforge_single_owner_governance_charter_v100.md`, SHA-256 `[verified digest]`, effective `[UTC timestamp]`. I attest that I am the single human owner of SignalForgeRuntime. I accept the System Owner role and may exercise the listed decision capacities myself. This adoption is prospective only. It does not retroactively authorize or alter prior source decisions, failed attempts, permits, leases, receipts, checkpoints, accepted outputs, or production actions. It does not accept the observation-only phase-journal policy or authorize any live production operation.

**Reject this charter:**

> I, `[full human identity and owner identifier]`, reject `docs/recovery/signalforge_single_owner_governance_charter_v100.md`, SHA-256 `[verified digest]`. Rationale: `[specific reason]`. No authority or approval is created by this rejection.

An owner decision is effective only when its immutable record is durably written and its digest is captured in workflow evidence. No approval flag is supplied by Codex or inferred from the shell. The standard workflow remains `CLOSE -> DOCUMENT -> MARK ACCEPTED -> ADVANCE`; do not mark accepted or advance before the evidence and owner record are complete.

## 7. Formal adoption procedure

1. The human owner reviews this exact charter and verifies its file SHA-256.
2. The owner supplies their full identity and stable owner identifier in the adoption record. The project statement that there is one owner does not identify that person; Codex must not fill in the identity.
3. The owner explicitly approves or rejects using Section 6. Create one immutable record at `artifacts/current_run/signalforge_single_owner_governance_charter_v100/charter_adoption_decision_v100.json`; record its SHA-256. If the directory or record already exists, do not overwrite it; create a new versioned decision record that references the prior record.
4. Close and document the gate: hash the charter and decision record, verify the adoption fields and scope, and preserve the supporting evidence.
5. The owner records the gate as accepted through the repository's established workflow acceptance process, appending the evidence reference while preserving ledger history and workflow-lock integrity. There is no dedicated charter-adoption CLI identified in the current accepted workflow. Do not hand-edit pointers to imply adoption.
6. Advance only to the next explicitly authorized gate. This adoption alone does not change the active Stage 15 next gate or authorize production work.

Until these steps finish, this document remains a proposal and the earlier absence of a named approver remains unresolved.

## 8. Gate 536 successor-source qualification after adoption

After charter adoption, the System Owner may act as Production Qualification Owner for this one source decision. The independent review already recommends acceptance, but the owner must still reproduce/inspect the evidence and make a separate explicit source-qualification decision.

Candidate identities:

- ZIP: `artifacts/current_run/gate536_test_source_successor_candidate_2d3a94d0_v1.zip`
- Verified ZIP SHA-256: `203a60bc84da4de8efbf4ae5531b34f52154034b788a746ca9739c0f44572b85`
- Package manifest SHA-256: `4c20d84e29146af6240483d5be211e53f3fe375eb68bc638dade5ad784a9edda`
- Payload SHA-256: `f16268ea6f77ac4c1a0d56504a4c537b8d803fce8ea44ea94d9f3168d5e263ea`
- Prepared qualification record payload SHA-256: `aaf11ac1eabb4f2f13e0d500e1ebe9a3731ccc4223971515ca1ef1959e886747`
- Original Gate 536 test pin: `181263ff75e724ee2e33d8d33b08154c6c8952272a50798e8431b6b775dfb595` (preserve unchanged)

From the repository root, revalidate before deciding:

```powershell
$ExpectedZipSha = '203a60bc84da4de8efbf4ae5531b34f52154034b788a746ca9739c0f44572b85'
$ZipPath = 'artifacts/current_run/gate536_test_source_successor_candidate_2d3a94d0_v1.zip'
$ActualZipSha = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
if ($ActualZipSha -ne $ExpectedZipSha) { throw 'Candidate ZIP digest mismatch; stop.' }
& .\artifacts\current_run\gate536_test_source_successor_candidate_2d3a94d0_v1\verify_successor.ps1 -PythonExe (Resolve-Path .\.venv\Scripts\python.exe).Path
if ($LASTEXITCODE -ne 0) { throw 'Successor Windows validation failed; stop.' }
if (Test-Path -LiteralPath 'src\signalforge') {
  & .\.venv\Scripts\python.exe -B -c "import sys; sys.path.insert(0,'src'); from tools.workflow.historical_replay.failed_lease_source_compatibility_v100 import verify_amendment; print(verify_amendment())"
  if ($LASTEXITCODE -ne 0) { throw 'Gate 547 source amendment verification failed; stop.' }
}
```

The package runner must report 21 tests passed and zero failures/errors. The Gate 547 verifier must report the exact accepted amendment scope. The owner also verifies the package manifest, all 12 source hashes, separate technical review, and unchanged Gate 536 original pin. Any mismatch blocks the decision.

**Accept wording:**

> I, `[owner identity]`, acting as System Owner / Production Qualification Owner under adopted charter SHA-256 `[charter digest]`, accept successor source package `artifacts/current_run/gate536_test_source_successor_candidate_2d3a94d0_v1.zip`, SHA-256 `203a60bc84da4de8efbf4ae5531b34f52154034b788a746ca9739c0f44572b85`, bound to prepared qualification record payload SHA-256 `aaf11ac1eabb4f2f13e0d500e1ebe9a3731ccc4223971515ca1ef1959e886747`, after reviewing its exact source inventory, validation, Gate 547 evidence, and independent technical review. The original Gate 536 accepted test pin remains unchanged. The original test bytes are unavailable; this is successor-source qualification and makes no byte-equivalence or historical behavioral-equivalence claim. This decision grants no recovery-policy approval, implementation authorization, disposition, permit issuance, phase-journal activation, reconstruction, continuation, live execution, or Stage 14 authority.

**Reject wording:**

> I, `[owner identity]`, acting as System Owner / Production Qualification Owner under adopted charter SHA-256 `[charter digest]`, reject candidate ZIP SHA-256 `203a60bc84da4de8efbf4ae5531b34f52154034b788a746ca9739c0f44572b85`, bound to prepared qualification record payload SHA-256 `aaf11ac1eabb4f2f13e0d500e1ebe9a3731ccc4223971515ca1ef1959e886747`. Rationale: `[specific reason]`. The original Gate 536 pin remains unchanged; no production authority is granted.

Record either decision as a new immutable `SOURCE_QUALIFICATION` record. Then follow `CLOSE -> DOCUMENT -> MARK ACCEPTED -> ADVANCE` for this source gate. Do not overwrite the prepared candidate record or original Gate 536 manifest/pin. Source qualification does not accept the observation-only phase-journal policy.

## 9. Current boundaries

- June 27 remains `FAILED_BLOCKED / UNKNOWN_PHASE`; this charter cannot reclassify or reopen it.
- The observation-only journal policy remains a separate later owner decision.
- Recovery disposition, permit issuance, and live continuation each need their own explicit immutable owner decision and retain all existing attempt, source, capacity, ownership, and lease checks.
- Current accepted workflow pointers identify Stage 15 as the next gate. The terminal compact file reports a sustain103 renewal blocker; the accepted workflow record supersedes that terminal output for the current workflow pointer. This charter does not reconcile or advance either workstream.
- No adoption, Gate 536 approval, source promotion, production activation, or live operation has occurred by preparing this proposal.
