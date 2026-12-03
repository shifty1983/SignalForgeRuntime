# Owner-operated authorization workflow v100

## Status and scope

This is an interactive serialization aid for decisions already made by the human System Owner. It does not make a decision, issue a permit, admit a lease, launch a worker, reconstruct a date, publish historical outputs, or update accounting/checkpoints. Each decision remains explicit and separate: `PERMIT_ISSUANCE` followed by `LIVE_PRODUCTION_CONTINUATION`.

The owner-authorship rule in the adopted Single-Owner Governance Charter permits mechanical serialization after the owner personally attests identity and enters each decision. The tool does not infer authority from chat, Windows/Git identity, or invocation. It has no password or cryptographic signing mechanism; the charter's human attestation procedure is the authority. The owner must review the printed evidence and type the explicit decision phrase and rationale for each record.

This version registers only the accepted `June27Canary` action. Its record builder consumes an `ActionContext`; it does not infer or reuse June 27 values as generic decision rules. Adding a future action requires its own accepted evidence locators and scope validator.

## Use

From the repository root in an interactive PowerShell console:

```powershell
.\tools\workflow\owner_authorize.ps1 -Action June27Canary
```

The script invokes the repository `.venv\Scripts\python.exe`. It revalidates the charter/adoption, accepted registry and v112 source map, prepared plan, one-date preflight, permit expiry, exceptional-attempt lineage, 443-date prefix reference, controller source, and current storage capacity/reservations before prompting. It reads storage governance through the existing snapshot/capacity APIs and compares the state-file hash before/after to ensure that check is read-only. If the permit has expired or an authority binding changed, it stops before prompting; it does not renew or regenerate the plan.

The printed summary shows the exact date, hard stop, release, plan and permit hashes, prefix, registry head, capacity, and expiry. The owner then enters the full identity and stable identifier exactly as recorded in the adopted charter. The owner must type exactly one phrase for each distinct decision, followed by a rationale:

```text
APPROVE PERMIT_ISSUANCE
REJECT PERMIT_ISSUANCE
APPROVE LIVE_PRODUCTION_CONTINUATION
REJECT LIVE_PRODUCTION_CONTINUATION
```

There are no defaults. An approved live decision is rejected unless the separately recorded permit decision is approved. Rejecting the permit requires rejecting the live decision in the same interaction. A rejection is recorded as a rejection; its authority flag remains false.

The current required destinations are:

- `artifacts/current_run/sustain103_v112_june27_preparation/permit_issuance_decision_v100.json`
- `artifacts/current_run/sustain103_v112_june27_preparation/batches/sustain103-june27-canary/june27_live_continuation_authorization.json`

Both paths currently contain malformed PowerShell text, not accepted JSON decisions. Before either path is vacated, the CLI verifies the exact known legacy hash and a byte-identical preservation copy, prints the hash, and requires the owner to type:

```text
PRESERVE AND REPLACE <exact destination filename> <displayed 64-character SHA-256>
```

For each path the utility first writes an immutable archive copy and a hash-bound, non-authorizing disposition receipt under `artifacts/current_run/sustain103_v112_june27_preparation/owner_authorization_publication_v100/`. It then moves the malformed file into `retired_malformed_destinations/` without deleting its bytes and publishes the new record using a fully written/fsynced sibling file and Windows `MoveFileExW` with `MOVEFILE_WRITE_THROUGH` and without `REPLACE_EXISTING`. Thus a concurrent valid decision cannot be overwritten. A changed, unknown, malformed-without-matching-copy, symlink, or conflicting destination blocks. This narrowly disposes of unaccepted preparation text only; it does not alter an accepted decision or historical record.

## Record content and binding

Each output uses the adopted charter envelope: `record_type`, `record_version`, `decision_id`, `decision_type`, `decision`, `owner`, `decided_at_utc`, `scope`, `validation`, `rationale`, `supersedes_decision_id`, and canonical `record_sha256`. The utility creates unique IDs and current UTC timestamps only after the owner enters the decision. It uses the accepted v111 canonical serializer/digest (`sort_keys=True`, compact separators, ASCII escaping).

The permit decision includes the exact release, plan, permit descriptor, prefix, source map, registry head, exceptional decision, original failed-attempt identity/history, June 27 scope, capacity result, expiry, and hard-stop exclusions. It sets `permit_issuance_authorized=true` only for an owner-entered approval, while `production_authority_granted=false` and `lease_activation_authorized=false` remain false in that record.

The live decision separately binds the permit descriptor and includes the **physical SHA-256 of the completed permit-decision file** plus its final path. It sets `production_authority_granted=true` only for a direct owner-entered approval. Its `fixture_only` field is false in production mode. The exact v111 live authorization validator then checks the published live record against the plan, permit descriptor, accepted registry, source authority, exception, and reference-only prefix. The v112 controller is only run with `--validate-only` for the idempotent verification path; this utility never calls `execute`.

The 443 accepted dates remain reference-only. The original June 27 failure remains `FAILED_BLOCKED / UNKNOWN_PHASE`; this workflow does not reset its count, retries, lease, or evidence. Permit expiry, capacity, source, ownership, and admission checks remain mandatory when the production controller is later invoked.

## Atomicity and interruption behavior

Decision files are serialized completely to a sibling pending file, flushed and `fsync`ed, then published without clobbering an existing name. A sibling exclusive lock prevents concurrent instances of this utility. Any unknown destination, stale evidence, existing lock, or publication error fails closed. Interrupted pending bytes are preserved under `interrupted_publications/` and never promoted just because they exist. If the permit decision was fully published before interruption, a later invocation verifies/reuses that immutable decision and asks the owner for a fresh, separate live decision; it does not ask for or rewrite the permit decision again. If both decisions were published, a later invocation verifies the pair and the original controller validator, then reuses them without prompting or appending duplicates. A valid record is never overwritten.

The test-only `-FixtureRoot` wrapper argument is intentionally hidden from help and accepts only a marked root under `artifacts/current_run/.isolated/`. Fixture records have `fixture_only=true`; the real v112 validator additionally requires the manifest, authorization, registry, prefix, and controller paths to remain isolated. These records cannot authorize canonical production admission.

## Validation

Focused Windows tests:

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.workflow.test_owner_authorize_v100 -v
.\.venv\Scripts\python.exe -B -m py_compile tools\workflow\owner_authorization\owner_authorize_v100.py tests\workflow\test_owner_authorize_v100.py
git diff --check
```

Tests run the PowerShell wrapper in fresh processes, write only beneath the isolated fixture root, and invoke the actual v112 `controller --validate-only` validator with fixture records. No fixture output is genuine production authorization.
