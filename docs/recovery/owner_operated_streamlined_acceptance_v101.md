# Owner-operated streamlined recovery acceptance v101

This is an interactive, nonexecuting owner-decision interface for a frozen candidate release. It does not itself accept a decision, modify the canonical registry during this engineering task, issue a permit, activate a lease, or authorize historical execution.

## Owner command

From the repository root, after inspecting the exact v101 review package and deciding to proceed, the human System Owner runs:

```powershell
.\.venv\Scripts\python.exe -B -m tools.workflow.governance.signalforge_streamlined_owner_acceptance_v101 --release-dir artifacts/current_run/signalforge_streamlined_recovery_release_v103
```

The program verifies the frozen ZIP, release manifest, complete source inventory, installed source bytes, validation report, review, predecessor evidence, and the accepted v112 and charter-adoption bindings before prompting. It prints the release digest, source count, registry predecessor (sequence 78 and its exact head), the unrecovered historical evidence-gap status, and false execution-authority flags.

The owner must personally enter the exact adopted owner identity, then exactly `APPROVE POLICY_ACCEPTANCE` or `REJECT POLICY_ACCEPTANCE`, and provide a rationale. A rejection is durably recorded as a separate immutable owner decision; the registry is not advanced. If policy is approved, the owner utility verifies the record and performs the documented append-only successor-registry migration and POLICY_ACCEPTANCE event. It then separately displays/prompts for SOURCE_QUALIFICATION. The owner must again enter the exact identity, exact decision phrase, and rationale. A source rejection leaves accepted policy intact and source qualification unaccepted. A source approval is recorded only after policy acceptance and is appended as a distinct event.

The owner may stop before either choice. Existing matching immutable decisions are verified and reused on restart; conflicts fail closed. The utility does not infer approval from a chat statement, operating-system account, or fixture result.

## Bindings and limits

POLICY_ACCEPTANCE binds the exact candidate amendment, release ZIP and source set, validation and review evidence, the byte-exact 78-event predecessor, the adopted charter identity, and the explicit historical gap:

- expected missing payload SHA-256: `b2413ff10c2d6d856da839bf91092db6980eb5ba99b1c1f3e53c13ac527740fc`
- currently observed operational file SHA-256: `812dc69a6b85470f09eadf67e4daaec1943fefcef8d173f95a5888c2e291252c`
- status: `UNRECOVERED_UNVERIFIED`; `historical_payload_verified=false`

SOURCE_QUALIFICATION is a separate decision binding the exact physical ZIP, release manifest, physical source inventory, validation report, technical-review artifact, every source/dependency identity, accepted v112 predecessor, and same registry predecessor. The event is ordered after POLICY_ACCEPTANCE.

Both decisions grant no permit issuance, lease activation, worker, reconstruction, publication, live-production, campaign, or continuation authority. The owner command performs administrative recording only. It does not authorize another attempt, revive either consumed June 27 attempt, resolve the missing historical payload, or prove genuine production output acceptance. Genuine reconstruction, publication, receipt, accounting, checkpoint acceptance and lease completion remain `PRODUCTION_PROOF_PENDING`.

The v103 package is a distinct candidate identity. The previous v100, v101, and v102 ZIPs are preserved unchanged as historical evidence, but none covers the final owner interface bytes; do not use them with this command.
