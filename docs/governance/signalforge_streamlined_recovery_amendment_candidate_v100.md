# SignalForge streamlined historical recovery amendment candidate v100

**Status: CANDIDATE ONLY. NOT ADOPTED. NOT CANONICAL AUTHORITY.**

This narrowly scoped amendment is prepared under the prospectively adopted Single-Owner Governance Charter. It does not adopt itself, accept any source, make an owner decision, change trading workflow state, or authorize execution.

## 1. Three boundaries

### POLICY

The System Owner explicitly accepts one exact recovery-policy package, one exact successor source release, any exceptional recovery disposition, and each bounded campaign. Decisions are separate immutable owner records. A normal campaign decision covers its declared dates and batches; it does not require a new owner decision for each ordinary date. A source change, exception, retry, expanded scope, or risk change remains outside the approved envelope.

The owner-operated bootstrap decision is the root authority for adopting this amendment. It is authored interactively by the human under the adopted charter, stored as an immutable owner decision outside the blocked v100 registry, and reviewed against the charter, this amendment, implementation hashes, and predecessor registry identity. A successor registry may recognize this record; it cannot manufacture or approve it.

### INTEGRITY

Historical decisions, source pins, accepted outputs, leases, receipts, accounting, and checkpoints remain immutable. A historical snapshot and current mutable operational state are different evidence classes. A current snapshot can prove the state observed now; it cannot satisfy a missing historical digest.

The admission-state payload at `artifacts/storage_governance/3638523009/admission_state_v100.json` remains `UNRECOVERED_UNVERIFIED`: expected SHA-256 `b2413ff10c2d6d856da839bf91092db6980eb5ba99b1c1f3e53c13ac527740fc`; currently observed SHA-256 `812dc69a6b85470f09eadf67e4daaec1943fefcef8d173f95a5888c2e291252c`. A gap disposition may record provenance, search limits, and owner acceptance of this uncertainty. It must never state that the missing bytes were recovered or verified.

### EXECUTION

An approved campaign is a bounded envelope over release/source map, plan, date set, batch rules, capacity/storage floors, worker identity, attempts/retries, and stop conditions. The controller may create scoped operational permit and lease artifacts within the envelope. It must stop for any integrity failure, scope change, capacity failure, unauthorized retry, ownership conflict, or unqualified source. It uses the original Stage 02–13 reconstruction, validation, publication, receipt, accounting, checkpoint, and lease-completion methods.

## 2. Append-only registry successor

The successor registry starts from a byte-exact copy of events 1–78 and verifies each file, the original head `4e87be85f3fe09a496d03cde5906b9e798488ec314e533ed17ba8aac3567e941`, and inventory digest `288902615acbbb48d343e62c1b48063976f4cd5c4b96af7d0d2fc72ff1252147`. It appends a migration/bootstrap event binding the exact predecessor and the owner-authored amendment decision. It never edits or resequences the v100 events and never changes `workflow/current`.

Migration is no-replace, same-volume, flush-before-publish, process-locked, idempotent, and recoverable only from complete matching pending bytes. Readers verify the full old prefix and successor tail. The registry can record policy, source qualification, gap disposition, fresh-lineage authorization, and campaign decisions, but it does not issue a permit or accept production output.

## 3. June 27 lineage

The original attempt `b6d0a70da88a4888903ee5d6734b9158` and consumed successor attempt `7762ceaa377644fd9b4ecda9a03e4f00` remain failed, immutable, and unavailable for reuse. Any future June 27 run requires a distinct owner-approved attempt and namespace referencing both consumed attempt IDs, a new lease, one attempt only, no retry dates, and an explicit hard stop before June 28. No failed record is reset or reclassified.

The current missing historical payload remains unverified. Any future policy that permits a new lineage despite the gap must require a separate, explicit, informed recovery disposition. That disposition does not substitute for the historical payload.

## 4. Qualification and acceptance

One complete successor release binds all runtime and dependency hashes. Unchanged historical dependencies remain part of that release identity and need not receive repeated file-by-file approval. Material changes require a new release qualification. Fixture evidence can verify control behavior but cannot prove genuine reconstruction or acceptance.

`COMPLETE_ACCEPTED` requires genuine production output to pass the original production validators and all authoritative publication, receipt, accounting, checkpoint, and lease-completion records to agree. The worker, controller, and outer CLI must propagate a failure as nonzero; no wrapper may report success after a failed child.

## 5. Bootstrap and owner interface

The proposed owner utility checks the adopted charter and owner identity, displays all bound hashes and scope, and asks the owner directly to enter `APPROVE <decision-type>` or `REJECT <decision-type>` plus rationale. It serializes and hashes the human-entered choice and publishes it atomically without replacement. It does not infer authority from a login, chat text, repository ownership, or tests. The decision remains pending until the successor registry validates its exact predecessor and evidence. The utility and policy are candidates until separately approved.

Proposed operator interface (not an existing accepted command):

```powershell
historical_production.ps1 -Action Resume
```

It must display the current campaign and stop state, verify policy/source/integrity, preflight capacity and ownership, and continue only within an accepted campaign. It is never a retry/reset command and does not run Stage 14.

## 6. Finite validation boundary

The candidate requires isolated Windows validation of owner approve/reject and identity mismatch; byte-exact 78-event migration; stale-head, corruption, interruption, duplicate, and concurrency rejection; gap truthfulness; fresh-lineage and campaign bounds; a multi-batch fixture campaign with no per-date owner interaction; fresh controller/worker subprocesses; storage mutation authorization; failure-code propagation; and original output acceptance regressions with genuine prior evidence only where read-only reuse is explicitly supported.

Synthetic fixtures cannot satisfy `REAL_SINGLE_PASS_RESULTS_REQUIRED`. Genuine June 27 reconstruction, production publication, accepted receipts, accounting, checkpoint transition, and lease completion remain production-only proof. No fixture result may set `COMPLETE_ACCEPTED`.

## 7. Protected baseline

This candidate preserves the accepted v112 runtime, the 78 existing registry events, all 443 accepted dates and their original ownership, both consumed June 27 failures, historical source bindings, permits, leases, receipts, checkpoints, and the trading workflow pointer. It grants no June 28-or-later execution, retry, permit, lease, worker, production continuation, or Stage 14 authority.
