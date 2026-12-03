# sustain103 June 27 Exceptional Successor Qualification Candidate v1.0.3

**Status: ISOLATED QUALIFICATION CANDIDATE. NOT ACCEPTED OR ACTIVATED.**

This record binds the frozen v1.0.2 predecessor package to the narrowly scoped
registry and controller/storage integration work developed under the owner's
authorization. It is a qualification package, not a live decision, permit,
lease, disposition, or production execution authorization.

## Frozen predecessor and authority

- Predecessor: `artifacts/current_run/sustain103_exceptional_successor_review_v102/sustain103_exceptional_successor_candidate_v102.zip`
- Predecessor SHA-256: `aab7f0d08232ee14b137a18cedbf1009aa5e14fdd5424f7a484c5adb2952c953`
- Predecessor manifest inventory SHA-256: `1cd9b38693142f893e9443ebd730a713df88037da9147afe52dd91102389835b`
- Accepted registry at qualification start: sequence 18, head `1d48249cb7ad34e4c6d505291ad9dbe1403e33b9a8512194422aabb93d4d1bbd`.
- Owner: Tony Greener, as bound by the accepted charter adoption.
- The user-provided authorization approves the amendment and qualification work. The accepted registry does not support the exceptional decision type or an independent gate transition from its current observation-journal gate. Therefore the approval was preserved as qualification input, not appended or represented as an accepted registry event.

The v1.0.2 ZIP and its 29 payload entries were independently checked. All 29 payload paths match their exact physical SHA-256 and size in this checkout. The ZIP digest matches the owner-supplied frozen candidate digest. No predecessor bytes were changed.

## Exact recovery scope

This candidate is limited to one separate exceptional lineage for:

- continuation `sustain103`, batch `sustain103_0056`, lease `2b50fecb297b4d40bceb468eda1d5284`;
- date `2023-06-27`, original attempt `b6d0a70da88a4888903ee5d6734b9158`;
- original parent plan SHA-256 `b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c`;
- original state `FAILED_BLOCKED / UNKNOWN_PHASE`, ordinary count 1, `max_attempts=1`, `retry_dates=[]`.

The original attempt, worker registration, stop evidence, lease, parent, and
batch remain immutable. A later exception decision must allocate a separately
identified lineage. It cannot turn into a retry or a same-attempt worker
re-entry. The exceptional BOUNDED_BATCH permit is limited to June 27, 28, 29,
30, and July 3, 2023. Batch 0057 must use its own ordinary v103 permit and a
distinct lease; the exception authority is not inherited.

## Accepted-prefix and storage semantics

The accepted prefix proof remains byte-identical:

- proof SHA-256 `0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a`;
- 443 accepted dates through June 26, prefix digest
  `807ff9d26d035576233148a2b581ca31bf343303f49b0954b3a518cc7ea17215`;
- 73 source bindings, digest
  `ff268c60785520caf0ad1089590ff6c593a50ccfb4bf7eb7e8a44edab85ff457`.

The v101 reference interface verifies acceptance receipts, manifests, lease
accounting, and checkpoint references. The prefix reference remains outside
successor ownership, accounting, and native checkpoint rows. Accepted output
bundles are not copied or reconstructed. The accepted proof does not rehash
the sealed Stage 02–13 payloads, and this qualification makes no such claim.

## Integration implementation

The successor adapter in this package:

1. anchors the exceptional decision event to the unchanged accepted registry
   sequence 18 and permits only candidate sequence 19 for the exact failure;
2. checks the separate exception allocation, exact five-date permit scope,
   expiry, original retry limits, source bindings, accepted-prefix reference,
   and capacity floor/reserve before the controller starts;
3. validates Windows worker PID/start identity and the controller identity
   before the fixture worker enters the original v103 worker CLI;
4. routes production date acceptance through the original v103 controller's
   guarded acceptance interface; it does not implement alternate publication
   or acceptance semantics;
5. requires later batches to use a new ordinary permit and lease.

The candidate registry extension is written only in `.isolated` fixture roots.
The accepted registry files and head were not changed. No accepted registry
event was created for this amendment or exception.

## Validation evidence

Reproducible Windows commands, from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests\test_sustain103_exceptional_successor_interfaces_v101.py
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests\test_sustain103_exceptional_successor_controller_fixture_v100.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_sustain103_june27_exceptional_attempt_candidate_v100.py
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests\test_sustain103_exceptional_successor_production_candidate_v103.py
.\.venv\Scripts\python.exe -m py_compile tools\workflow\governance\signalforge_exception_decision_extension_candidate_v102.py tools\workflow\historical_replay\sustain103_exceptional_successor_production_candidate_v103.py tests\test_sustain103_exceptional_successor_production_candidate_v103.py
git diff --check
```

The v1.0.2 predecessor suites reproduced at 10/10 interface tests, 4/4 actual
Windows controller/worker rehearsal tests, and 15/15 exceptional-allocation
tests. The new candidate tests cover concurrent and interrupted registry-event
publication, corruption, idempotence, exact scope and owner binding, permit and
capacity rejection, live-authority separation, and a Windows subprocess
preflight gate followed by the original controller/worker path and a standard
batch boundary (6/6 candidate tests passed).

The subprocess rehearsal uses deterministic fixture reconstruction and a
fixture lifecycle override. It exercises original v103 `main()`,
`BatchController.execute()`, `fresh_worker()`, worker CLI, `attach_worker()` and
PID/start identity handling, plus original storage admission, archive/publish,
receipt, accounting, checkpoint, cleanup, and lease completion methods. The
fixture override supplies reconstruction output and acceptance/oracle checks;
it does not establish genuine June 27 production-result acceptance.

## Remaining qualification blockers

The current accepted registry v100 rejects
`EXCEPTIONAL_ATTEMPT_AUTHORIZATION`. Its active administrative gate is
`ADMIN_OBSERVATION_ONLY_JOURNAL_POLICY_REVIEW_V100`; it cannot open the
exceptional gate until the current gate is closed, documented, accepted, and
advanced. Do not bypass that transition or append a candidate event to the
accepted registry.

The successful production lifecycle acceptance method also remains untested
with genuine June 27 outputs. `ProductionRecoveryLifecycle.accept_production_date`
requires `not self.fixture`, frozen historical selection, single-pass parity,
and the production qualification payload hashes. The Windows rehearsal
overrides `accept_production_date` only at its explicit fixture boundary. Do
not use fixture receipts as historical results. No code change should weaken
these guards to make a synthetic success pass.

Accordingly, this candidate is **BLOCKED from bounded production canary
readiness** pending: (a) accepted successor registry/policy support through
the administrative lifecycle; (b) source qualification of the exact v103
candidate; (c) a separate exceptional-attempt owner decision; (d) a new,
valid BOUNDED_BATCH permit and lease; (e) separate live continuation approval;
and (f) a production acceptance qualification seam that validates genuine
outputs without rerunning or modifying accepted dates.

The finite next procedure is: finish the currently active administrative gate
under its own authorization; advance to an exceptional-recovery admin gate;
accept the amendment and exact successor registry/controller source set;
record one June 27 exception decision linked to the unchanged FAILED_BLOCKED
attempt; issue a new permit/lease for the explicitly approved bounded date
scope; run the qualified candidate wrapper through the original v103 CLI; then
reconcile the June 27 receipt, native accounting, checkpoint, ownership, and
accepted-prefix overlay before separately authorizing later dates. No step is
implied by an earlier approval.

## Protected evidence

The June 26 accepted receipt, checkpoint generation 3, all 443 accepted-date
references, 73 source bindings, original June 27 FAILED_BLOCKED / UNKNOWN_PHASE
attempt and its count/policy, six trading workflow records, Stage 15 pointer,
permits, leases, and production manifests remain unchanged. No historical
reconstruction, production permit issuance, disposition, registry activation,
or live continuation was performed.
