# SignalForge Codex Instructions

## Scope

These instructions apply to the entire repository rooted at:

C:\Users\02011715\Documents\SignalForgeRuntime

Treat this repository as a governed prospective trading-system rebuild.

Do not silently change architecture, ownership, semantics, or accepted workflow state.

## Source of truth

Before changing anything, read:

1. workflow\current\workflow_ledger.md
2. workflow\current\workflow_contract.json
3. workflow\current\signalforge_current_workflow.json
4. workflow\current\signalforge_current_stage_status.json
5. workflow\current\signalforge_current_provenance_manifest.json
6. workflow\current\CURRENT_WORKFLOW.lock.json

If these disagree, reconcile the discrepancy explicitly.
Do not blindly overwrite the older or newer source.

Also inspect the latest run outputs:

artifacts\current_run\terminal_output\compact_result.txt
artifacts\current_run\terminal_output\errors.txt
artifacts\current_run\terminal_output\run_console.txt

When a compact result exists, treat its decision, blockers, and next_gate as the
latest execution evidence unless a later accepted workflow record supersedes it.

## Governing workflow rule

CLOSE -> DOCUMENT -> MARK ACCEPTED -> ADVANCE

Work one bounded gate at a time.

Do not advance a layer before the current layer is closed, documented, and accepted.

If a run fails, reconcile only the failing seam.
Do not launch broad audits, broad rebuilds, or unrelated cleanup.

## Engineering implementation workflow

Before editing source files, establish a bounded work package:

- State the operational milestone and a measurable success condition.
- Identify the authoritative predecessor state, production owner, and evidence that must remain unchanged.
- Trace the actual entrypoint through the dependencies required to reach the milestone, plus its direct and indirect consumers. Keep this trace scoped to the affected path rather than auditing the repository.
- Inspect relevant versions, interfaces, schemas, registry events, source hashes, manifests, and accepted authority.
- Check parent/child process boundaries and initialization requirements, including interpreter identity, working directory, repository-root checks, filesystem ownership, Windows path limits, and atomic file operations where applicable.
- Identify the immediate next operation that will consume the changed output and inventory known compatibility issues before implementing.

The work package must name its target milestone, included components and consumers, required invariants, necessary changes, positive and negative validation, completion criteria, and stop conditions. Complete the smallest end-to-end bounded workflow, not only the first failing function. Resolve newly discovered dependencies within the same authorized boundary before declaring readiness. If resolution requires additional production authority or materially expands scope, stop at that boundary and report it.

Do not expand a bounded dependency trace into an unrelated architecture audit or cleanup.

## Integrated validation and release freeze

Unit tests are necessary but do not establish an integrated milestone by themselves. Where the affected path uses them, validate actual CLI entrypoints, controller/worker call sequences, fresh subprocess behavior, accepted registry event versions and predecessor history, source qualification and resolver interoperability, real manifest loaders and owned-root checks, Windows path and atomic-publication behavior, authoritative production validators, and the immediate downstream consumer.

Use isolated, fail-closed fixtures for operations that require production authority. Label fixture-only results accurately; synthetic acceptance is never evidence of genuine historical production acceptance. Do not mutate protected production state to make an integration test pass.

Do not freeze a release or propose source qualification until the complete bounded integration path has passed. Before freezing, verify the full source inventory and versioned interfaces, exercise the qualification lifecycle against the appropriate accepted predecessor snapshot, verify the release resolver and next required consumer, and confirm no source patch is needed after acceptance. Each production release still requires its own explicit authorized source-qualification decision. Never bypass registry or source-integrity checks to avoid an approval.

## Evidence reuse and recurring blockers

Reuse accepted artifacts, source hashes, receipts, manifests, and validation results only when their exact scope and identity still match the current operation. Compute hashes from physical files; do not use manually transcribed hashes as authority. Reject real mismatches rather than silently substituting values. Do not rerun expensive tests merely because a new task starts or reopen an accepted gate without a demonstrated material incompatibility.

If the same class of blocker appears a second time, stop patch-and-retry. Trace the shared interface or dependency chain, determine whether the underlying contract is defective, and validate the smallest systemic correction with all known consumers. This escalation does not authorize unrelated changes and does not automatically authorize another version, registry extension, governance proposal, or release package.

## Production architecture

The production decision path is:

STATE
  ->
FORECAST
  ->
OPPORTUNITY
  ->
BOUNDED STRUCTURE CONSTRUCTION / SEARCH
  ->
FORECAST-CONDITIONED VALUATION
  ->
EXECUTION / FILL
  ->
INCUMBENT + NEW-ENTRY ACTION VALUATION
  ->
PORTFOLIO RE-OPTIMIZATION
  ->
ENTRY / TRANSITION / EXIT ORDER HANDOFF

Historical replay must call the same prospective production engines.

Core principle:

BUILD PROSPECTIVE CORE ENGINE FIRST
  ->
HISTORICAL REPLAY CALLS THAT ENGINE
  ->
PAPER RUNTIME CALLS THAT ENGINE

Do not maintain separate historical/backtest decision logic.

## Anti-drift rules

Do not use any of the following as live production decision authority unless the
current workflow explicitly authorizes it:

- old backtest selectors
- backtesting ranking logic
- historical Stage 04 strategy mappings
- Strategy Family Eligibility as a live eligibility filter
- Historical Expectancy sign as a live filter
- positive/negative expectancy gating
- SFE filtering
- Cartesian option-structure construction
- stale historical portfolio allocation
- incumbent ownership priority
- automatic HOLD priority
- current Alpaca account state as historical replay capital

Historical Expectancy is supporting calibration/evidence only.

Forecast and Opportunity are production inputs.
Opportunity is characterization/scheduling context, not a replacement valuation objective.

## Construction

Construction is bounded search, not Cartesian enumeration.

Current production ownership includes:

src\signalforge\engines\construction\bounded_candidate_generator.py
src\signalforge\engines\construction\search_topology_registry.py
src\signalforge\engines\construction\opportunity_scheduler.py

Do not reintroduce old backtest construction logic.

## Valuation

Forecast-conditioned valuation must use production valuation engines.

Current production ownership includes:

src\signalforge\engines\valuation\market_anchored_option_repricing_v100.py
src\signalforge\engines\valuation\forecast_conditioned_scenarios_v100.py
src\signalforge\engines\valuation\forecast_conditioned_structure_valuation_v100.py

Theoretical Pareto retention is not a scalar rank.
Do not replace it with average score, max score, or Historical Expectancy sign.

## Execution / Fill

Current production ownership includes:

src\signalforge\engines\execution\marketable_quoted_execution_cost_v100.py
src\signalforge\engines\execution\probabilistic_execution_structural_prior_v100.py
src\signalforge\engines\execution\paper_execution_observation_handoff_v100.py

Current probabilistic execution is a structural prior, not empirical live truth.

Do not use fill probability as capital relief.

Do not invent quantity-aware execution scaling.

Until explicitly recalibrated, the accepted paper allocation rule is:

max_quantity_per_selected_structure = 1

## Incumbent semantics

Existing positions and new entries compete under the same forward valuation framework.

Allowed incumbent actions:

HOLD
CLOSE
REDUCE
ROLL
DEFEND
RESTRUCTURE
REPLACE

HOLD is not the default.

Historical cost basis is accounting/PnL attribution only.
It is not forward action-selection authority.

Use current executable liquidation value as the incumbent opportunity-cost baseline.

## Portfolio Re-Optimization

Production ownership includes:

src\signalforge\engines\portfolio_construction\defined_risk_capital_authority_v100.py
src\signalforge\engines\portfolio_construction\portfolio_reoptimization_v100.py
src\signalforge\engines\portfolio_construction\paper_portfolio_risk_policy_v100.py
src\signalforge\engines\portfolio_construction\base_quantity_execution_consistency_cap_v100.py

Accepted paper policy semantics:

- total simultaneous exact max loss:
  min(10% of account equity, broker options buying power)

- per-symbol exact max loss:
  min(total SignalForge risk budget, 2% of account equity)

- one selected structure per symbol

- quantity per selected structure = 1 until quantity-aware execution is explicitly calibrated

- zero-risk quantity cap = 1

Do not tune these policies from the current candidate set.

Do not use:
- Historical Expectancy as a filter
- negative-EV hard prefilter
- fill probability as capital relief
- scenario p05 as mathematical max loss

## Broker and order handoff

Broker for paper runtime is Alpaca.

Do not suggest or substitute another broker unless explicitly requested.

Current production order ownership includes:

src\signalforge\engines\order_handoff\entry_transition_exit_order_contract_v100.py
src\signalforge\runtime\brokers\alpaca\option_order_payload_v100.py

Current order contract rules:

- frozen allocation is not a submit-ready order
- fresh execution quote is required at emission
- fresh limit price is required at emission
- fresh account and position validation is required
- allocation provenance/staleness must be revalidated
- PAPER environment guard must pass
- no live order emission unless explicitly authorized

Never expose, print, copy, persist, or commit Alpaca API credentials.

## Historical replay rules

Historical replay is production-engine replay.

Do not use broad wrapper discovery to execute stages.

A historical stage runner is authorized only when its bounded semantics are explicit.

For a single-date historical canary:

- decision date must be explicit
- output boundary must be explicit
- no full-calendar or broad rebuild side effect is allowed
- no current Alpaca equity/buying power may be used as historical capital
- do not invent historical starting capital
- zero incumbents may be used only as a structural interface canary, not as historical performance truth

If an accepted historical artifact already exists, reuse it only when both are proven:

1. exact date/grain/data semantics
2. production-engine provenance

Same-date coincidence alone is not chain provenance.

For historical production recovery, preserve accepted dates and receipts, failed-attempt counts and immutable failure evidence, and the distinction between historical source identities and successor runtime identities. Keep original production admission, ownership, storage, and acceptance guards active; enforce exact date boundaries and prevent unintended continuation. Never change Stage 02-13 calculation semantics to repair recovery controls, and never substitute synthetic results for genuine historical output validation.

## Agent quota / large-run policy

Do not use the coding agent to execute large historical data runs by default.

For expensive historical canaries, bulk replays, or long-running computations:

1. Inspect the repository.
2. Implement the bounded gate.
3. Run focused unit/integration tests only.
4. Produce the exact PowerShell command for the full historical run.
5. STOP.

The user will execute the full historical run manually in PowerShell.

The agent may execute the full historical run only when:
- the run is demonstrably small/bounded, or
- the user explicitly authorizes the agent to execute it.

Do not spend agent quota on large deterministic computations that PowerShell can execute directly.

Use Luna High as the default implementation model. Optimize for fewer complete iterations rather than shorter individual responses: read authoritative repository evidence instead of reconstructing state from chat, avoid repeating completed analysis, start with focused tests, and run broader integration checks only where the dependency trace requires them. Model choice is operator guidance and grants no technical or governance authority.

## Superseded historical canary behavior

Do not rerun the generic historical canary harness that heuristically selected runners.

The earlier heuristic historical Forecast runner was invalid because it had:

- no explicit date argument
- no explicit output boundary
- broad/unbounded behavior markers

Historical Forecast must use the explicit bounded historical Forecast adapter or
a directly bound production Forecast call.

## Dynamic current checkpoint handling

The six `workflow/current` records and latest terminal outputs are the required source of current trading-workflow state. Verify them before acting; do not treat a date, stage, or next gate written elsewhere in this file or in chat as the current checkpoint. Also inspect the applicable administrative registry, production manifests, and recovery evidence for the bounded task.

The canonical trading-workflow pointer and a historical-recovery or administrative registry may describe different scopes. Neither automatically supersedes the other. Reconcile the scope and evidence explicitly; if records disagree, explain the discrepancy before changing state. Use the latest valid compact run result unless a later accepted workflow record supersedes it. Keep this reconciliation bounded to the task.

## Archived 2026-07-10 Opportunity canary requirements

The following date-specific criteria are retained as historical guidance only. They do not identify the current gate or authorize a run. Apply them only if the verified current workflow explicitly selects this canary.

For the 2026-07-10 Opportunity canary, do not launch a generic Opportunity wrapper.

An existing Opportunity artifact may be reused only if it proves:

- decision date = 2026-07-10
- exact 193 x 5 symbol/horizon grain
- no duplicate symbol/horizon keys
- no SFE live filter
- no Historical Expectancy live filter
- production Opportunity provenance
- physical Forecast -> Opportunity provenance

If valid Opportunity data exists but Forecast chain provenance is missing, stop at
that provenance seam.

If no usable Opportunity output exists, bind the exact single-date production
Opportunity call inputs.

Do not skip ahead to Construction.

## Terminal-output convention

Every runnable package or bounded workflow must overwrite:

artifacts\current_run\terminal_output\compact_result.txt
artifacts\current_run\terminal_output\errors.txt
artifacts\current_run\terminal_output\run_console.txt

Exactly these three shared terminal files should be maintained.

Package-specific JSON/JSONL evidence remains in its own artifact directory.

Do not place package-specific JSON evidence into the shared terminal-output directory.

## Windows conventions

Primary shell is PowerShell under the repository .venv.

Use short extraction/runtime directories when needed, such as:

C:\sf_<suffix>

Avoid excessive Windows path lengths.

PowerShell runners must be ASCII-safe source and written as UTF-8 with BOM.

Avoid non-ASCII punctuation in .ps1 files.

## Package conventions

For bounded workflow packages:

- use precise version/suffix naming
- keep the gate narrow
- produce deterministic compact output
- preserve existing accepted artifacts
- do not overwrite an existing production module with a different SHA silently
- if a target module already exists with a different SHA, stop and reconcile explicitly
- include compile/static checks
- include package SHA-256
- do not emit orders unless the gate explicitly authorizes emission

## Run-analysis behavior

When asked to analyze the latest run:

1. Read compact_result.txt first.
2. If is_ready is false, read errors.txt.
3. Read run_console.txt only as needed.
4. Read package-specific evidence only when compact/errors are insufficient.
5. Report:
   - is_ready
   - decision
   - blocker_count
   - important counts/invariants
   - next_gate
6. If clean, propose exactly one bounded next gate.
7. If failed, reconcile exactly the failing seam.

Do not ask the user to paste logs that already exist in the workspace.

## Modification behavior

Before modifying code:

- identify the exact gate
- identify the production owner
- identify accepted predecessor artifacts
- identify the intended output contract
- identify what must remain unchanged

Prefer additive modules/adapters over invasive rewrites when a narrow seam is sufficient.

Do not mutate canonical historical data unless the gate explicitly authorizes canonical mutation.

## Git behavior

Do not commit automatically unless explicitly requested.

Before a requested commit:
- show concise changed-file summary
- run relevant compile/tests
- inspect git diff
- avoid committing generated secrets or credentials

## Reporting style

Be concise and operational.

Do not drift into broad architecture discussion when a bounded implementation step is available.

When a gate completes, report:

is_ready
decision
blocker_count
important counts/invariants
next_gate
artifact paths
module/package SHA values when relevant

If the result is clean, say whether it closes, documents, and accepts the current gate.

Do not collapse these distinct states into one success claim: `IMPLEMENTED`, `TESTED_IN_ISOLATION`, `RELEASE_QUALIFICATION_READY`, `SOURCE_ACCEPTED`, `PREFLIGHT_READY`, `PREPARED_NOT_AUTHORIZED`, `EXECUTION_AUTHORIZED`, and `COMPLETE_ACCEPTED`. Report the actual milestone reached, tests run or reused, real entrypoints exercised, downstream compatibility, modified files, protected evidence status, production versus fixture scope, remaining authorization gates, and exactly one recommended next action.
