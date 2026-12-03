# sustain103 June 27 successor runtime release v111

## Scope

This candidate is a successor runtime for the single date `2023-06-27` in batch `sustain103-june27-canary`. It preserves the accepted v110 runtime, historical source map, original failed-attempt record, and the 443-date accepted prefix by immutable reference. It uses max-dates 1 and will stop before June 28 (`2023-06-28`).

This package does not authorize production. It grants no production authority. Source qualification, exceptional-attempt authorization, permit issuance, lease activation, worker launch, reconstruction, publication, and continuation remain separate decisions.

## Corrections

The v111 controller child reconstructs its release-qualification context from the manifest and registry locations passed by the parent. It invokes the accepted v110 manifest validator, independently resolves the accepted v111 release map through the v107 administrative registry verifier, then binds the process-local context before entering the original `BatchController.execute()` path. The worker child repeats that verification before worker registration. No Python global or `ContextVar` is assumed to cross a process boundary.

The v107 registry successor preserves events 1-66 and verifies their original schemas. It appends one six-event `SOURCE_QUALIFICATION` lifecycle only for an exact owner decision bound to the current registry sequence/head, the exact release package, source inventory, validation evidence, accepted prefix, and immediate predecessor release. Every future release requires another separate immutable owner decision. The CLI does not auto-approve or grant production authority.

## Reproducible isolated validation

```powershell
.\.venv\Scripts\python.exe -B -m py_compile tools\workflow\governance\signalforge_admin_registry_successor_v107.py tools\workflow\historical_replay\sustain103_successor_runtime_release_resolver_v111.py tools\workflow\historical_replay\sustain103_june27_release_context_handoff_v111.py tools\workflow\historical_replay\sustain103_june27_one_date_successor_v111.py
.\.venv\Scripts\python.exe -B -m unittest tests.test_sustain103_june27_release_context_handoff_v111 tests.test_sustain103_registry_release_successor_v107 -v
.\.venv\Scripts\python.exe -B tools\workflow\historical_replay\build_sustain103_successor_runtime_release_v111.py
```

The v107 registry tests use byte-exact copies of canonical events 1-66 below `artifacts/srjpf/`. They never write to `workflow/governance/decision_registry_v100`. Tests append one distinct owner-approved fixture decision per release and verify sequence/head checks, interruption recovery, idempotence, conflict rejection, and a separately approved successor release. The child integration uses the original prepared June 27 manifest and its 443-date prefix reference in isolated fixture locations. A fresh Windows process binds the accepted release context, runs the original `BatchController.execute()` admission checks against in-memory fixture governance, then a separate fresh worker process enters the original `batch.worker()` path and reaches `attach_worker()`. That fixture throws before registration persistence; it launches no worker of its own, performs no storage mutation, and is not a production execution or historical result.

The release builder independently runs `py_compile` and the focused Windows unittest suite before creating the ZIP. It records actual test counts, command return codes, and output hashes in `validation_report.json`, then rechecks every frozen source hash after validation. The report is external hash-bound evidence and is not part of the ZIP payload to avoid a self-referential package digest.

## Owner source-qualification procedure

The candidate ZIP is not accepted by packaging or test success. The sole System Owner must separately record an immutable `SOURCE_QUALIFICATION` decision for the exact physical ZIP digest, release manifest, package manifest, complete runtime inventory, validation report, accepted-prefix proof, immediate v110 predecessor ZIP, guide, and sequence-66 registry head. The owner decision must set all production, permit, lease, worker, reconstruction, publication, and continuation authority fields to false.

After the exact owner decision is independently verified, the isolated rehearsal command is:

```powershell
.\.venv\Scripts\python.exe -B -m tools.workflow.governance.signalforge_admin_registry_successor_v107 qualify-successor-release --registry <isolated-copy-of-events-1-through-66> --decision <owner-decision.json> --repo . --source-root .
```

The canonical write requires a separate owner-authorized operation and is not performed as part of candidate validation. No permit, lease, worker, or reconstruction is authorized by this package.
