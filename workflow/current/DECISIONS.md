# SignalForge Current Architecture Decisions

**Locked:** 2026-08-28  
**Workflow contract:** 1.0.136

These decisions capture the architecture agreed for the current forward system.
They are intended to prevent accidental drift during implementation.

## D001 — Six-problem live decision architecture

State -> Forecast -> Opportunity -> Construction/Search -> Execution/Fill -> Portfolio Allocation.

## D002 — No Strategy Family Eligibility in current live path

Do not insert Strategy Family Eligibility between Opportunity and Construction/Search.

## D003 — Forecast remains quantitative authority

Opportunity supplies characterization/context; it does not duplicate Forecast numeric payloads.

## D004 — Bounded forecast-conditioned Construction

Do not enumerate the full grammatical contract Cartesian universe. Use actual expirations, forecast-conditioned strike geometry, and the live Construction registry/validators.

## D005 — Forecast-conditioned valuation replaces historical expectancy as live structure selector

Historical expectancy is demoted from the primary live ranking mechanism to calibration, validation, prior/shrinkage, and model-monitoring evidence.

## D006 — Execution/Fill model is required and separate

Do not fold liquidity/fill heuristics into theoretical Construction valuation. The Execution/Fill layer remains required after theoretical candidate valuation/retention.

## D007 — Repricing is an internal Construction/Search capability

Build forecast-horizon mark-to-market repricing as part of the valuation subsystem inside Construction/Search, not as a new top-level decision stage.

## D008 — Multi-time valuation for cross-expiry structures

Calendars/diagonals may require settlement of a near leg before the main forecast horizon and mark-to-market valuation of surviving legs later. Scenario valuation must support this path.

## D009 — Forecast descriptors are not a presumed three-moment joint distribution

Use the producer-native v1.4.8 semantic contract. Build an explicit downstream scenario model rather than imposing the retired v1.0.132 cross-field moment identity.

## D010 — Separate theoretical value from executable value

Construction/Search produces theoretical forecast-conditioned value. Execution produces fill/slippage/cost/capacity estimates. Portfolio consumes execution-adjusted value.


## Historical expectancy

Historical expectancy remains valuable, but it is **not the primary live
structure selector**.

Allowed roles:

- historical calibration
- forecast validation
- valuation calibration
- model residual/error analysis
- prior/shrinkage evidence where explicitly designed
- execution calibration once fill outcomes exist
- portfolio calibration/monitoring

Prohibited default role:

> Do not restore historical expectancy as the primary live structure eligibility/ranking stage without an explicit architecture decision change.

## Current next implementation

`04h_mark_to_market_pricer`

Build a forecast-horizon mark-to-market repricing kernel canary. This is an
internal Construction/Search valuation capability. It does not replace the
required downstream Execution/Fill model.

<!-- BEGIN DECISION_FORECAST_PHYSICAL_SURFACE_TARGET_V1315 -->
## Decision — Forecast physical surface/target authority accepted

**Decision ID:** `FORECAST_PHYSICAL_SURFACE_TARGET_COMPLETE_ACCEPTED_V1315`

The Forecast physical historical surface and its forward-target contract are COMPLETE / ACCEPTED.

Locked decisions:

1. Physical coordinates are `atm_iv_30d`, `skew_25delta`, and `atm_term_slope`.
2. `skew_forecast` and `term_structure_forecast` are nonphysical descriptors and are not direct IV coordinates.
3. The canonical historical physical panel is the v1314 250,239-row / 193-symbol / 1,317-date authority.
4. The forward-target owner is the accepted v1220 `build_forward_targets(rows)` contract.
5. The target universe is exactly 15 roots: 3 coordinates x horizons 5/10/20/40/60 calendar days.
6. v220 numeric parity is not a closure requirement; v220 remains semantic/schema reference only.
7. Historical expectancy is not live ranking/filter authority.
8. Construction/Search must consume, not reinterpret, the closed physical Forecast contract.
9. Overall Forecast remains ACTIVE_UPDATE; downstream advancement remains prohibited.
10. Next Forecast sublayer is historical v1.4.8 replay performance/materialization.

Evidence: `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_physical_surface_semantic_closure_v1314\physical_surface_semantic_closure_v1314.json`  
Evidence SHA-256: `a6b4df6724b92d8fc87dd2d72b7525c24d45321859bd2f32bc382ed5ee057879`
<!-- END DECISION_FORECAST_PHYSICAL_SURFACE_TARGET_V1315 -->

<!-- SIGNALFORGE_FORECAST_HISTORICAL_V148_MATERIALIZATION_V1329_BEGIN -->
## Accepted decision — historical v1.4.8 Forecast materialization

The historical Forecast materialization sublayer is accepted as complete.

Locked facts:

1. Canonical historical Forecast materialization contains **1,282/1,282 target dates** through **2026-07-10**.
2. Remaining target dates are **0**.
3. Frozen v1.4.8 Forecast semantics/source were **not modified**.
4. The performance optimization is execution-only: repeated 5th/95th percentile quantiles reuse one prepared/sorted `global_returns` vector while preserving exact frozen quantile semantics.
5. Exact parity was proven before canonical use; canonical canary outputs matched the optimized shadow by exact file hash.
6. Historical replay/materialization performance work is closed for this Forecast update.
7. Overall `02_forecast` remains `ACTIVE_UPDATE`.
8. Downstream Opportunity/Construction advance remains unauthorized.
9. Next gate is physical Forecast calibration followed by OOS validation.
10. Evidence: `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_v148_full_materialization_completion_validator_reconciliation_v1328\v148_full_materialization_completion_validator_reconciliation_v1328.json` (`8e9a3333d639088c40377bd1ce09e74a31171f2120de9f5c223d32776cc7fbda`).
<!-- SIGNALFORGE_FORECAST_HISTORICAL_V148_MATERIALIZATION_V1329_END -->

<!-- SIGNALFORGE_FORECAST_HISTORICAL_V148_RECLOSURE_V1372_BEGIN -->
## Forecast historical v1.4.8 materialization — corrected scope reclosed

Historical v1.4.8 materialization is **COMPLETE_ACCEPTED** at the corrected
current scope:

- required Forecast decision dates: **1,313**
- last required/materialized date: **2026-08-21**
- physical all-date edge: **2026-08-27**
- right-censored physical dates: **2026-08-24 through 2026-08-27**
- corrected date authority: **v1358**
- canonical materialization root: **v1268**
- completion reconciliation: **v1369**
- old-partition write-set preservation: **v1370**
- final validation: **v1371**
- byte-for-byte snapshot claim: **False**
- preservation claim: **write_set_semantic_preservation**

The prior 1,282-date / 2026-07-10 scope is historical provenance only and is no
longer the current materialization scope.

Forecast overall remains **ACTIVE_UPDATE**. Downstream advance remains
unauthorized until Forecast calibration and final Forecast closure are accepted.
<!-- SIGNALFORGE_FORECAST_HISTORICAL_V148_RECLOSURE_V1372_END -->

<!-- SIGNALFORGE_FORECAST_PHYSICAL_CALIBRATION_V1399_BEGIN -->
## Accepted decision — Forecast physical calibration

`FORECAST_PHYSICAL_CALIBRATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED`

The corrected expanding walk-forward OOS evidence selected
`ZERO_CHANGE_FALLBACK` for all 15 physical coordinate × horizon cells.

This 0/15 result is accepted without post-hoc tuning.

Current-date application is a separate additive physical-output surface; the
frozen v1.4.8 Forecast and descriptor fields are not overwritten.

Forecast remains `ACTIVE_UPDATE`; downstream advancement remains unauthorized
until the overall Forecast layer is explicitly closed.
<!-- SIGNALFORGE_FORECAST_PHYSICAL_CALIBRATION_V1399_END -->

<!-- SIGNALFORGE_FORECAST_LAYER_V1403_BEGIN -->
## Accepted decision — Forecast layer

`FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED`

Forecast is complete and accepted.

The final closure is based on the actual semantic closure records in
`workflow/current`, not exact historical decision-string matching.

The live Forecast stage is already `COMPLETE_ACCEPTED` at
`stages.1.status`. Historical sublayer closure status fields are retained as
historical facts and are not mutated.

All three Forecast sublayers are accepted. Corrected physical calibration
selected zero-change fallback for all 15 cells. Current-date physical outputs
remain a separate additive sidecar and do not overwrite the frozen v1.4.8
Forecast descriptor fields.

Advancement out of Forecast is authorized. The next gate is to verify the
existing Opportunity handoff against the closed Forecast contract before
resuming Construction.
<!-- SIGNALFORGE_FORECAST_LAYER_V1403_END -->

<!-- SIGNALFORGE_FORECAST_OPPORTUNITY_HANDOFF_V1409_BEGIN -->
## Accepted decision — Forecast → Opportunity handoff

`FORECAST_TO_OPPORTUNITY_HANDOFF_DOCUMENTED_COMPLETE_ACCEPTED`

The existing v1.5.19 Opportunity artifact is retained unchanged.

It aligns exactly 965/965 with both the closed Forecast authority and the
separate physical Forecast sidecar.

The earlier `strategy_family` field-name blocker is closed as a false positive:
the two State-derived fields are null/inert across the current Opportunity
rows, provenance records `strategy_family_logic = "none"`, and AST/token
validation found zero executable Strategy Family Eligibility or selector
references in the current Opportunity producers.

Opportunity remains characterization/context. Forecast remains quantitative
authority. Neither layer owns Construction decisions.

The next layer must use bounded Forecast-conditioned Construction/Search.
The old full-Cartesian construction path is not authorized.
<!-- SIGNALFORGE_FORECAST_OPPORTUNITY_HANDOFF_V1409_END -->

## v1425 — Construction/Search rebuild foundation COMPLETE_ACCEPTED

- Treat Construction as the existing granular `04a...04k` stage sequence; do not invent or repurpose a single overall Construction stage record.
- Preserve all existing granular stage records and statuses.
- Existing accepted legacy Construction records are historical evidence, not current rebuild authority unless explicitly rebound by the replacement path.
- Accept the replacement foundation: 193 requests, 193 envelopes, 168,416 contracts across 193 symbols, and Forecast-conditioned search dimensions.
- Retire the old 104,940-contract / 36-symbol population and old Stage04 symbol restriction.
- Keep Strategy Family Eligibility, old Cartesian Stage05, and historical expectancy live filtering/ranking unauthorized.
- Hard numeric caps and candidate generation remain unbound.

## v1427 — Construction/Search hard search-cap policy COMPLETE_ACCEPTED

- Accept hard search budgets from v1426: 10 unique expiries/request, 10 ordered multi-time expiry pairs, 24 strikes/right/expiry, 4 partner strikes/anchor, 480 leg references/request, 64 candidates/operator/request, 512 candidates/request, and 98,816 globally.
- Require lazy/streaming generation and stop when budgets are exhausted.
- Forbid all-strike-pair, all-expiry-pair, full-Cartesian, and generate-everything-then-truncate workflows.
- Search scheduling is not final live economic ranking.
- Strategy Family Eligibility and historical expectancy remain excluded from live search authority.
- Preserve all existing granular 04-stage records/statuses unchanged.
- Next define the Construction-native topology/operator registry; do not generate candidates yet.

## v1433 — Construction-native topology operator registry COMPLETE_ACCEPTED

- Accept 16 bounded Construction-native operators from the live Construction engine runtime registry.
- Explicitly exclude `short_call`, `short_put`, `short_straddle`, and `short_strangle` under the bounded-risk policy.
- Lock calendars and diagonals to multi-time `front DTE < back DTE` semantics.
- Bind the prospective core registry `src/signalforge/engines/construction/search_topology_registry.py`.
- Preserve the 64/operator/request, 512/request, and 98,816 global candidate ceilings.
- Keep Strategy Family Eligibility, old Stage04 strategy mapping, historical expectancy scheduling, and full Cartesian construction unauthorized.
- Preserve all existing granular 04-stage records/statuses unchanged.
- Do not enumerate or generate candidates yet; next build the prospective bounded candidate-generator core.

## v1435 — bounded candidate-generator core COMPLETE_ACCEPTED

- Accept `src/signalforge/engines/construction/bounded_candidate_generator.py` as the prospective bounded Construction/Search generator core.
- Accept synthetic validation at 512 candidates, 16/16 operator coverage, 32/operator, zero grammar violations, and zero duplicate candidate keys.
- Preserve the hard limits: 10 expiries/request, 10 ordered multi-time pairs, 24 strikes/right/expiry, 4 partner strikes/anchor, 64 candidates/operator/request, 512/request, and 98,816 globally.
- Keep Strategy Family Eligibility, old Stage04 strategy mapping, historical expectancy search input, full Cartesian generation, and generate-then-truncate unauthorized.
- Preserve all existing granular 04-stage records/statuses unchanged.
- Do not authorize live candidate generation yet. Next bind the core to the frozen v1.5.46 validators.

## v1438 — diagonal strike relation reconciled to frozen grammar

- v1437 proved exactly 16 failures: 8 call diagonals and 8 put diagonals; every sampled failure was same-strike front/back.
- Supersede only the prior diagonal strike relation `TWO_DISTINCT_OR_EQUAL_STRIKES_ALLOWED_BY_OPERATOR` with `TWO_DISTINCT_STRIKES_REQUIRED`.
- Preserve calendars as same-strike multi-time structures.
- Update only the prospective topology registry and bounded candidate generator; frozen v1.5.46 sources and adapter remain unchanged.
- Require 512/512 synthetic frozen parity after reconciliation.
- Preserve all granular 04-stage records/statuses unchanged.
- Authorize only one current-date request canary next; the 193-request run remains unauthorized.

## v1442 — one-request current-date bounded Construction canary COMPLETE_ACCEPTED

- Accept the deterministic median-contract-count canary selection: MCHI, 312 contracts, 5 expirations, 156 calls and 156 puts.
- Accept 512 bounded candidates with all 16 operators represented, zero duplicate keys, and zero equal-strike diagonals.
- Accept exact deterministic replay of the candidate-key sequence.
- Accept 512/512 frozen v1.5.46 validation with zero exceptions.
- Bind the prior diagonal/frozen-validation checkpoint by semantic decision/status fields; resolved live key `diagonal_distinct_strike_frozen_grammar_reconciliation_v1439`.
- Preserve Strategy Family Eligibility as non-authoritative and historical expectancy as excluded from live search scheduling.
- Preserve all granular 04-stage records/statuses unchanged.
- Do not authorize the 193-request run yet. First bind Opportunity CHARACTERIZATION_CONTEXT into bounded-search scheduling/tie-breaking without making it an eligibility gate.

## v1447 — Opportunity characterization context scheduler binding COMPLETE_ACCEPTED

- Bind the closure directly to the accepted v1443 scheduler-binding result.
- Do not require an accepted v1444/v1445/v1446 closure artifact to exist.
- Require 512 baseline and 512 conditioned candidates, 16/16 operator membership, deterministic conditioned replay, zero duplicate keys, zero equal-strike diagonals, and 512/512 frozen v1.5.46 parity.
- Bind the installed `opportunity_search_context.py` and `bounded_candidate_generator.py` by exact SHA-256 from v1443.
- Preserve Forecast as quantitative authority and Opportunity as characterization-context tiebreak only.
- Do not restore Strategy Family Eligibility, historical-expectancy scheduling, hard-cap mutation, or full Cartesian generation.
- Preserve every granular 04-stage record and status unchanged.
- Do not authorize the 193-request run in this closure; require a separate readiness gate.

## v1450 — 193-request bounded generation readiness COMPLETE_ACCEPTED

- Accept the v1448 population readiness reconciliation for all 193 current-date Construction requests.
- Bind the full 168,416-contract / 193-symbol universe and exact 965-row Forecast + 965-row Opportunity populations.
- Accept zero bounded-pool preflight errors across all 193 requests.
- Preserve the hard ceilings: 64/operator/request, 512/request, 98,816 globally.
- Preserve Opportunity as `DETERMINISTIC_TIEBREAK_ONLY`; it does not change operator membership or hard caps.
- Keep Strategy Family Eligibility, historical expectancy search input, old Stage04 mappings, and full Cartesian generation disabled.
- Preserve all granular 04-stage records/statuses unchanged.
- Authorize the population-wide 193-request bounded generation next; do not authorize valuation or Execution/Fill.

<!-- SIGNALFORGE_FORWARD_STATUS_BEGIN -->
## Prospective Forward-Rebuild Authority

Updated: `2026-09-02T03:00:19.750199Z`

- Strategy Family Eligibility: **RETIRED from live path**
- Construction/Search: **COMPLETE_ACCEPTED**
- Forecast-conditioned valuation: **COMPLETE_ACCEPTED**
- Theoretical Pareto: **COMPLETE_ACCEPTED**
- Historical Expectancy: **supporting evidence only**
- Execution/Fill: **COMPLETE_ACCEPTED_FOR_PAPER_STRUCTURAL_MODEL**
  - fill probability: modeled structural prior
  - slippage: modeled structural prior
  - capacity: modeled soft prior
  - partial fill: modeled structural prior
  - legging risk: modeled structural prior
  - paper empirical calibration: pending
  - live empirical calibration: pending
- Existing-position Action Generation: **NEXT**
- Portfolio Re-Optimization: **WAITING**

Next gate: `BUILD_EXISTING_POSITION_ACTION_GENERATOR`

`bambpt` remains unauthorized until incumbent action generation exists.
<!-- SIGNALFORGE_FORWARD_STATUS_END -->

