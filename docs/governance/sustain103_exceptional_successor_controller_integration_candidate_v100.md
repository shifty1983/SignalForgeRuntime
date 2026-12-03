# sustain103 exceptional successor controller integration candidate v100

## Status and scope

This is an unaccepted development candidate for isolated engineering review. It
does not authorize the June 27 recovery, adopt the proposed exceptional-attempt
amendment, extend a permit, modify the accepted registry, or enable production
execution. The June 27 historical attempt remains `FAILED_BLOCKED / UNKNOWN_PHASE`
with attempt count 1, `max_attempts=1`, and `retry_dates=[]`.

The fixture suite consumes the existing 443-date accepted-prefix proof at
`artifacts/current_run/sustain103_june27_exceptional_attempt_integration_candidate_v100/accepted_prefix_physical_proof_v100.json`.
Its physical SHA-256 is pinned in the fixture adapter. The proof records parent
plan `b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c`, 443
accepted dates through June 26, 2023, 73 source bindings, and prefix digest
`807ff9d26d035576233148a2b581ca31bf343303f49b0954b3a518cc7ea17215`.
Sealed Stage 02–13 archive payloads are not rehashed by this test.

## What the Windows rehearsal exercised

The wrapper invokes the original v103 `main()` in a `.venv` subprocess. The
original `BatchController.execute()` admits a fixture lease, reserves each
date, invokes the original `fresh_worker()` launcher, waits for the child, and
uses the original controller acceptance/resume/close path. The child invokes
the original `worker()` CLI, storage `attach_worker()`, lifecycle constructor,
and full-chain reader validation callback. The run then uses the original
governed archive writer, sealed-bundle verification, publication intent and
same-volume promotion, checkpoint commit, lease accounting reconciliation,
date finish, and lease close methods.

Fixture substitutions are deliberately explicit:

1. `reconstruct_once()` writes deterministic fixture rows for the 15 expected
   logical Stage 02–13 files. It does not call historical engines or calculate
   real historical results.
2. The fixture `accept_production_date()` makes fixture receipt metadata, then
   delegates publication, checkpoint, accounting, and cleanup to the original
   lifecycle methods. Its receipt validator checks the fixture-only receipt
   shape and archive metadata; it is not production acceptance authority.
3. The fixture storage root and permits use the native storage implementation
   in fixture mode. A fixture-only reservation hook binds the June 27 storage
   reservation to the separately allocated exceptional lineage ID without
   changing the original failed lease or its attempt row.
4. A diagnostic wrapper records the controller identity at the call site of
   the original `fresh_worker()`. The child registration identity matches the
   worker PID/start identity stored by `attach_worker()`. The child-reported
   Windows `os.getppid()` identity did not match the controller lease owner in
   this environment, so it is retained as diagnostic evidence and is not used
   as ownership authority.

The unchanged original production `ProductionRecoveryLifecycle` rejects the
fixture reconstruction and acceptance methods by design. The test subclass
overrides those two boundaries only. No production controller, storage source,
or trading calculation was changed.

## Accepted-prefix and checkpoint semantics

The fixture adapter writes a compact, immutable reference manifest for the 443
accepted dates. It references existing receipt, bundle, batch, lease, and
checkpoint evidence; it copies no accepted outputs and does not claim the
successor lease owns them. It records `payloads_rehashed=false` because the
sealed archive payloads were not independently rehashed here.

The batch 0056 successor lease accounts only for June 27, 28, 29, 30, and July
3. Its own recovery ledger reaches generation 5. The separate batch 0057 fixture
uses a distinct bounded permit and lease for July 5 and its own checkpoint.
`successor_lineage_index_v100.json` links these ledgers to the accepted-prefix
reference without merging their accounting or checkpoint entries. The accepted
prefix remains outside every successor lease's owned root and accounting set.

## Test coverage

The integration tests cover:

- actual Windows `.venv` controller-to-worker CLI launches and zstandard import;
- durable worker registration with matching PID/start identity;
- deterministic publication, immutable receipt, accounting, checkpoint, and
  scratch release for five batch 0056 dates;
- complete-run resume idempotence;
- a distinct batch 0057 lease/permit and predecessor-ledger linkage;
- interrupted and idempotent reference-manifest creation, proof corruption,
  wrong source bindings, expiry, capacity, active ownership, and invalid owner
  decision behavior through the existing candidate validators;
- byte-hash preservation of the original parent, batch 0056 manifest, storage
  admission state, original stop record, accepted checkpoint, and June 26
  receipt.

Run with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests\test_sustain103_exceptional_successor_controller_fixture_v100.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_sustain103_june27_exceptional_attempt_candidate_v100.py
```

## Remaining production integration gaps

The original controller has no supported API for importing an accepted-prefix
reference into a new continuation. Its checkpoint API creates accepted entries
only from bundles owned and published under the active lease, and its accounting
reconciler accounts physical files under that lease. This candidate therefore
keeps accepted-prefix ancestry in a separate reference/index record. A production
successor controller must receive an approved contract and implement an
explicit reference-only lineage link while keeping the existing lease checkpoint
and accounting rules intact.

The accepted registry does not accept the exceptional-recovery decision type;
the amendment, registry extension, fixture decision, and fixture permit are not
production authority. The original failed parent, batch, lease, worker
registration, attempt, stop record, permit, and source bindings remain immutable.
No live operation has been executed.

## Consolidated owner acceptance procedure

After independent source-hash review, the sole System Owner may issue one
prospective decision accepting the exact exceptional-attempt amendment, registry
extension, successor lineage/reference contract, and implementation/test hashes
as a package. The owner decision must preserve the original June 27 attempt as
`UNKNOWN_PHASE / FAILED_BLOCKED`, keep its count and retry policy unchanged, and
authorize no live execution.

After that package is accepted through the administrative registry, a separate
live authorization sequence is required: (1) authorize the exact exceptional
attempt disposition/allocation against the immutable original evidence; (2)
issue a separately bound permit for the exact successor dates, source hashes,
lease, accepted-prefix reference, capacity, and expiry; (3) explicitly authorize
production continuation. These decisions are distinct. This candidate supplies
no live command and is not a basis to execute any of them.
