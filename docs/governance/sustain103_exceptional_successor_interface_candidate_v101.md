# sustain103 exceptional successor interfaces v101

**Status:** isolated development candidate for owner implementation review. It
does not accept the exceptional amendment, alter the administrative registry,
create a production lease or permit, or authorize June 27 execution.

## Accepted-prefix interface

`open_accepted_prefix_view()` verifies the existing 443-date physical proof,
its parent plan identity and unchanged 73-binding map, and the referenced
receipt, batch-manifest, lease, and checkpoint records. It returns the original
date/receipt/bundle/control-record identities as `INHERITED_COMPLETE_ACCEPTED`
references. It does not copy outputs, reopen or rehash sealed Stage 02-13
payloads, create receipts, add dates to a new lease, or write checkpoint or
accounting entries. The verified proof expressly records that payloads were
not independently rehashed; this implementation preserves that limitation.

`create_prefix_reference()` is deliberately restricted to `.isolated` test
roots while the exceptional amendment and registry extension are unaccepted.
It uses write-once pending/fsync/link/readback behavior and is idempotent after
interruption. This is not a production import/write command.

`build_history_view()` joins two disjoint namespaces:

- inherited dates point to their original receipt, accounting owner, lease and
  native checkpoint, with `lease_owned=false` and
  `native_checkpoint_entries=false` in the successor view;
- successor dates must already have matching `COMPLETE_ACCEPTED` rows in the
  successor lease's own checkpoint and accounting, plus a receipt at the
  lease-owned accepted bundle path.

The original native checkpoint remains authoritative for each successor date.
The view does not merge inherited rows into it. Overlap, unaccepted dates,
extra/missing accounting rows, receipt mismatch, bad permit digest/scope/expiry,
and stale active owner identity fail closed. The original v103 controller still
performs admission, current-plan source-pin verification, capacity/permit
checks, ownership reconciliation, and output conflict checks.

## Successor-date acceptance seam

`accept_successor_date()` accepts only the exact original v103
`BatchController`, its original `fresh_worker`, original selection loader, and
the original `DateOwnedScratchRecoveryLifecycle`; fixture subclasses and
callbacks are rejected. It delegates to `BatchController.accept_worker()`.
That original method and lifecycle retain ownership of worker marker integrity,
frozen selection, archive/reader validation, immutable receipt, publication,
checkpoint, accounting, and cleanup. It does not create a fixture receipt or
change their semantics.

The adapter is not called by the unmodified v103 `execute()` loop and cannot
authorize an exceptional lineage. Its use requires a separately accepted
successor controller package to route the original worker result to this seam,
an accepted exception decision, and the ordinary v103 permit/admission gates.
The production acceptance branch has not been exercised with real June 27
historical outputs; doing so would require the separately authorized live
historical execution, which is outside this task.

## Administrative registry boundary

The accepted registry v100 currently permits only `POLICY_ACCEPTANCE`,
`CHARTER_ADOPTION_RECOGNITION`, and `SOURCE_QUALIFICATION`. Its validator
rejects `EXCEPTIONAL_ATTEMPT_AUTHORIZATION`. The included decision-extension
candidate validates a fixture decision against the accepted registry head but
writes a separate fixture event; it does not append that decision to the
accepted registry chain. Safe production incorporation requires a separately
hash-bound and owner-approved successor registry implementation that verifies
all existing events unchanged and adds this one decision type under the exact
June 27 gate and scope. That successor verifier/append path is not implemented
or activated here. The current candidate cannot record or authorize a
production exception.

The original amendment candidate also says inherited dates must be imported
into the new owned root and successor checkpoint/accounting. That contradicts
the reference-only implementation and would blur ownership. The package
includes the narrowly scoped, still-unaccepted
`sustain103_exceptional_attempt_prefix_reference_erratum_v100.md`, which
clarifies that inherited dates remain owned/accounted/checkpointed by their
original leases and are represented in a separate lineage view. It does not
authorize a source transition or an exception. The owner decision must bind
both the original amendment and this erratum.

## Validation boundaries

The existing Windows rehearsal remains the integration evidence for actual
v103 `main()`, `BatchController.execute()`, `fresh_worker()`, worker CLI,
`attach_worker()`, lifecycle construction, worker PID/start identity, zstandard
import, native publication, receipt, checkpoint, accounting, cleanup, and the
0056-to-0057 lease/permit boundary. The explicit substitutions remain:

1. the worker `reconstruct_once()` writes deterministic fixture rows rather
   than invoking historical calculations;
2. the fixture lifecycle supplies synthetic result/receipt validation at the
   test boundary, then delegates archive/publication/checkpoint/accounting/
   cleanup methods to the original storage lifecycle;
3. fixture permits and storage roots are isolated and do not authorize live
   production.

Therefore this validates controller/storage integration structure, not
production June 27 result acceptance. No accepted date is reconstructed by
the fixture run.

## Evidence and reproducibility

Candidate implementation: `tools/workflow/historical_replay/sustain103_exceptional_successor_interfaces_v101.py`
SHA-256 `d7b04ef1f1d9f80ef9b198b63ccd0dc4d34aeca18f015912a4fe5815154ee55c`.
Focused tests: `tests/test_sustain103_exceptional_successor_interfaces_v101.py`
SHA-256 `97c0d466f2c252d574d2eb8601c90942cd0353af283f4d73ba6766d418cdf494`.
Hash-bound validation inventory: `docs/governance/sustain103_exceptional_successor_interface_validation_v102.json`;
the candidate package manifest pins its physical digest.
The prior isolated controller/worker fixture remains separately bound to its
v100 sources; no v100 source was overwritten in this task.

Focused checks use the repository virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests\test_sustain103_exceptional_successor_interfaces_v101.py
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests\test_sustain103_exceptional_successor_controller_fixture_v100.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_sustain103_june27_exceptional_attempt_candidate_v100.py
```

The v101 interface suite covers the 443-date proof/control references,
interrupted and repeated reference creation, source-map/proof tampering,
reference-only ownership, successor checkpoint/accounting consistency,
missing receipts, duplicate prefix scope, expired/mismatched permits, stale
owner identity, and rejection of fixture controllers by the production
acceptance seam.

The exceptional allocation candidate now binds the permit scope to the exact
owner decision, registry event, exceptional attempt ID, and accepted-prefix
digest. The allocation receipt stores a canonical permit-intent digest; the
final bounded permit then includes the allocation receipt hash, avoiding a
cyclic digest while making the permit and allocation mutually verifiable.
Production use still requires an accepted registry extension and a validated
successor controller to call this verification before admission/acceptance.

Validation is reproduced on Windows with `.venv` in package v102: v101
interface tests **10/10** (97.23 seconds); original controller/worker subprocess rehearsal
**4/4** (237.98 seconds); exceptional-attempt tests **15/15** (60.87 seconds); Python compilation and
`git diff --check` passed. The rehearsal uses synthetic Stage outputs at the documented fixture
passed. The rehearsal uses synthetic Stage outputs at the documented fixture
boundary; it does not validate real June 27 production acceptance.

## Live-state protection

The source plan, source pins, accepted receipts, checkpoint generation 3, June
27 failure/worker registration/stop evidence, original lease, and production
workflow pointer are read-only inputs. No live disposition, permit, controller,
worker, reconstruction, publication, Stage 14, or performance computation was
executed. The June 27 attempt remains `FAILED_BLOCKED / UNKNOWN_PHASE`, count
1, `max_attempts=1`, `retry_dates=[]`.

## Acceptance gates still required

1. Sole System Owner acceptance of the exceptional-attempt policy amendment,
registry decision-type extension, successor reference/checkpoint contract,
and exact implementation/test hashes.
2. Source qualification of this interface adapter and any controller routing
   source. No live parent plan, attempt, receipt, permit, or source pin is
   rewritten by that qualification.
3. Separate immutable owner decision for the exact June 27 exceptional lineage.
4. New lease and bounded permit bound to approved source hashes, the accepted
   prefix reference, capacity, dates and expiry.
5. Separate live continuation authorization.

Until each gate is recorded, this package is an isolated engineering
candidate, not production authority.
