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

## Superseded historical canary behavior

Do not rerun the generic historical canary harness that heuristically selected runners.

The earlier heuristic historical Forecast runner was invalid because it had:

- no explicit date argument
- no explicit output boundary
- broad/unbounded behavior markers

Historical Forecast must use the explicit bounded historical Forecast adapter or
a directly bound production Forecast call.

## Current historical checkpoint

Do not trust this section blindly; verify it against workflow/current and latest
terminal outputs before acting.

Expected latest accepted checkpoint at handoff:

- prospective production path through Phase 14: COMPLETE_ACCEPTED
- integrated historical production binding preflight: ACCEPTED
- historical canary date: 2026-07-10
- explicit single-date historical Forecast adapter: ACCEPTED
- historical Forecast output:
  965 rows
  193 symbols
  horizons 5,10,20,40,60
  exact 193 x 5 grain
  production provenance proven
  Forecast process not reexecuted

Expected next bounded gate:

RUN_SINGLE_DATE_HISTORICAL_OPPORTUNITY_CANARY

If local workflow/current or terminal evidence says otherwise, use the local evidence
and explain the discrepancy before changing anything.

## Historical Opportunity gate requirements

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
