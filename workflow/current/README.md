# SignalForge Current Workflow

**Workflow contract version:** 1.0.136  
**Architecture decision date:** 2026-08-28  
**Current data date:** 2026-08-27

This directory is the repository source of truth for the **intended current
SignalForge decision workflow**, its accepted stage status, and the provenance
of the scripts/wrappers/artifacts used to establish the current state.

## Locked runtime architecture

```text
STATE
  ↓
FORECAST
  ↓
OPPORTUNITY
  ↓
CONSTRUCTION / SEARCH
  ├─ bounded contract search
  ├─ valid structure generation
  ├─ forecast-conditioned scenarios
  ├─ multi-time settlement where required
  ├─ mark-to-market repricing
  ├─ payoff-distribution scoring
  └─ theoretical Pareto/candidate retention
  ↓
EXECUTION / FILL
  ├─ fill probability
  ├─ slippage / execution cost
  ├─ capacity
  ├─ partial-fill / legging risk
  └─ execution-adjusted value
  ↓
PORTFOLIO ALLOCATION
  ↓
ORDER / PAPER RUNTIME HANDOFF
```

## Decisions that must not drift

1. **No Strategy Family Eligibility** in the current live path.
2. Forecast is the quantitative authority; Opportunity is characterization.
3. Construction/Search is **bounded and forecast-conditioned**, not a Cartesian
   enumeration of every grammatical option combination.
4. Forecast-conditioned valuation replaces **historical expectancy as the
   primary live structure selector**.
5. Historical expectancy is retained as calibration/validation/prior evidence,
   not deleted.
6. The **Execution/Fill model remains required** after theoretical valuation.
7. Repricing is an internal capability of Construction/Search valuation, not a
   new top-level decision stage.
8. Cross-expiry structures may require multi-time settlement and repricing.
9. Producer-native Forecast semantics govern; the retired v1.0.132 moment model
   must not be reintroduced as a hard gate.
10. Portfolio Allocation consumes execution-adjusted candidates rather than raw
    theoretical rank alone.

## Current implementation position

**Completed:** market-anchored mark-to-market repricing kernel canary v1.0.138.

**Completed:** forecast-conditioned multi-time scenario model canary v1.0.139.

**04j canary accepted:** multi-time structure valuation plumbing v1.0.141.

**Active 04j refinement:** bind skew and term-structure Forecast coordinates
to contract-specific scenario IV before candidate retention.

The scenario model follows that kernel in implementation order, although the
runtime valuation flow is scenario → settlement/repricing → distribution
metrics.

## Stage status

| ID | Stage | Status | Accepted evidence present |
|---|---|---|---|
| `01_state` | State Estimation | `COMPLETE_PRESERVED` | yes |
| `02_forecast` | Forecast | `COMPLETE_ACCEPTED` | yes |
| `03_opportunity` | Opportunity Characterization | `COMPLETE_ACCEPTED` | yes |
| `04a_current_option_chain` | Current Option Authority / Chain Materialization | `COMPLETE_ACCEPTED` | yes |
| `04b_structure_search_request` | Structure Search Request | `COMPLETE_ACCEPTED` | yes |
| `04c_adaptive_search_envelope` | Forecast-Conditioned Adaptive Search Envelope | `COMPLETE_ACCEPTED` | yes |
| `04d_registry_bounded_topology` | Registry-Reconciled Bounded Construction Topology | `COMPLETE_ACCEPTED` | yes |
| `04e_validator_bound_construction` | Validator-Bound Bounded Candidate Generation | `COMPLETE_ACCEPTED_CANARY` | yes |
| `04f_forecast_semantic_contract` | Producer-Native Forecast Semantic Contract | `COMPLETE_ACCEPTED` | yes |
| `04g_horizon_repricing_capability` | Horizon Repricing Capability Check | `COMPLETE_ACCEPTED_DIAGNOSTIC` | yes |
| `04h_mark_to_market_pricer` | Forecast-Horizon Mark-to-Market Repricing Kernel | `ACTIVE_NEXT` | n/a |
| `04i_forecast_scenario_model` | Forecast-Conditioned Scenario Model | `PENDING_REQUIRED` | n/a |
| `04j_structure_valuation` | Forecast-Conditioned Structure Valuation | `PENDING_REQUIRED` | n/a |
| `04k_candidate_retention` | Theoretical Candidate Retention / Pareto Set | `PENDING_REQUIRED` | n/a |
| `05_execution_fill` | Execution / Fill Model | `PENDING_REQUIRED_NOT_ABANDONED` | n/a |
| `06_portfolio_allocation` | Portfolio Allocation | `PENDING_REQUIRED` | n/a |
| `07_order_handoff` | Order / Paper Runtime Handoff | `PENDING_DOWNSTREAM` | n/a |

## Files in this directory

- `signalforge_current_workflow.json` — machine-readable intended architecture
  and locked decisions.
- `signalforge_current_stage_status.json` — completed/pending stage registry.
- `signalforge_current_provenance_manifest.json` — accepted artifacts plus
  discovered script/wrapper provenance and SHA-256 hashes.
- `DECISIONS.md` — human-readable architecture decision ledger.
- `CURRENT_WORKFLOW.lock.json` — hashes of the current workflow-control files.

## Change policy

Any future script that materially changes the live decision path should update
this directory in the same commit. A stage should not be marked complete merely
because code exists; it requires accepted physical evidence.

A deliberate architecture change is allowed, but it should be made explicit in
the decision ledger rather than emerging indirectly through implementation.

<!-- BEGIN FORECAST_PHYSICAL_SURFACE_TARGET_CLOSURE_V1315 -->
## Forecast physical surface + targets — COMPLETE / ACCEPTED

Accepted by v1.0.315 from v1314 evidence.

- Canonical physical coordinates: `atm_iv_30d`, `skew_25delta`, `atm_term_slope`.
- Historical physical panel: 250,239 rows, 193 symbols, 1,317 dates, 2021-06-01 through 2026-08-27.
- Forward targets: exact 15-key contract = 3 coordinates x 5 horizons (5/10/20/40/60 calendar days).
- `skew_forecast` and `term_structure_forecast` remain nonphysical Forecast descriptors.
- v220 remains semantic/schema reference only; numeric parity is not required.
- v1302-v1312 are diagnostic provenance only.
- Overall `02_forecast` remains `ACTIVE_UPDATE`.
- Downstream advancement is not authorized.
- Next Forecast sublayer: historical v1.4.8 replay performance/materialization.

See `FORECAST_PHYSICAL_SURFACE_TARGET_CLOSURE.md` and accepted evidence `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_physical_surface_semantic_closure_v1314\physical_surface_semantic_closure_v1314.json`.
<!-- END FORECAST_PHYSICAL_SURFACE_TARGET_CLOSURE_V1315 -->

<!-- SIGNALFORGE_FORECAST_HISTORICAL_V148_MATERIALIZATION_V1329_BEGIN -->
## Forecast historical v1.4.8 materialization closure

**Status:** `COMPLETE_ACCEPTED`  
**Stage:** `02_forecast` remains `ACTIVE_UPDATE`  
**Downstream advance:** `NO`

The historical native-horizon Forecast v1.4.8 materialization is complete and accepted:

- Completed target dates: **1,282 / 1,282**
- Remaining target dates: **0**
- Terminal decision date: **2026-07-10**
- Native Forecast row contract on available dates: **193 symbols × 5 horizons = 965 rows**
- Horizons: **5, 10, 20, 40, 60**
- Frozen Forecast source mutation: **none**
- Canonical materialization was completed through the proven quantile-batched resumable adapter.

Performance and exact-parity evidence used to authorize completion:

- Quantile helper exact-parity comparisons: **2,783**
- Exact-parity failures: **0**
- One-date real Forecast speedup: **1.769×**
- Two-date resumable speedup: **1.717×**
- Two-date canonical canary: exact hash parity on both dates
- Full historical completion evidence: `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_v148_full_materialization_completion_validator_reconciliation_v1328\v148_full_materialization_completion_validator_reconciliation_v1328.json`
- Completion evidence SHA-256: `8e9a3333d639088c40377bd1ce09e74a31171f2120de9f5c223d32776cc7fbda`

This closes only the **historical v1.4.8 materialization** sublayer. It does **not** close the overall Forecast stage.

Next Forecast gate: **physical Forecast calibration and out-of-sample validation**. Opportunity and Construction remain parked until Forecast is fully documented `COMPLETE_ACCEPTED`.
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
## Forecast physical calibration — COMPLETE_ACCEPTED

The Forecast physical calibration sublayer is closed and accepted.

- corrected OOS calibration: 0/15 calibrated-model cells beat zero-change
- accepted cell policy: ZERO_CHANGE_FALLBACK for all 15 cells
- current-date physical output: separate additive 965-row sidecar
- decision date: 2026-08-27
- exact sidecar join coverage: 965/965
- frozen Forecast descriptor fields: preserved
- Forecast overall status: ACTIVE_UPDATE
- downstream advance authorized: false
- next gate: FINAL_FORECAST_LAYER_DOCUMENTED_CLOSURE

See `FORECAST_PHYSICAL_CALIBRATION_CLOSURE.md`.
<!-- SIGNALFORGE_FORECAST_PHYSICAL_CALIBRATION_V1399_END -->

<!-- SIGNALFORGE_FORECAST_LAYER_V1403_BEGIN -->
## Forecast layer — COMPLETE_ACCEPTED

The Forecast layer is fully closed and accepted.

- physical surface / target semantics: COMPLETE_ACCEPTED
- corrected historical v1.4.8 materialization: COMPLETE_ACCEPTED
- physical calibration: COMPLETE_ACCEPTED
- live Forecast stage status: COMPLETE_ACCEPTED
- current decision date: 2026-08-27
- current Forecast rows: 965
- current Forecast symbols: 193
- physical calibration policy: ZERO_CHANGE_FALLBACK for all 15 cells
- physical sidecar exact join coverage: 965/965
- frozen v1.4.8 Forecast mutation: none
- downstream advance authorized: true

Next gate:
`VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST`

See `FORECAST_LAYER_CLOSURE.md`.
<!-- SIGNALFORGE_FORECAST_LAYER_V1403_END -->

<!-- SIGNALFORGE_FORECAST_OPPORTUNITY_HANDOFF_V1409_BEGIN -->
## Forecast → Opportunity handoff — COMPLETE_ACCEPTED

The interface from closed Forecast to the existing Opportunity layer is closed
and accepted.

- Forecast: COMPLETE_ACCEPTED
- Opportunity: COMPLETE_ACCEPTED
- Opportunity rebuild required: false
- join key: `(symbol, decision_date, horizon_days)`
- Opportunity ↔ Forecast matched keys: 965/965
- Opportunity ↔ physical Forecast sidecar matched keys: 965/965
- Strategy Family Eligibility authority in Opportunity: false
- strategy-family selection authority in Opportunity: false
- Construction authority in Opportunity: false
- Opportunity role: CHARACTERIZATION_CONTEXT
- Forecast role: QUANTITATIVE_AUTHORITY
- Forecast mutation: none
- Opportunity mutation: none

Forecast and Opportunity remain separate inputs to bounded Construction/Search.

Next gate:
`BIND_BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT`

See `FORECAST_OPPORTUNITY_HANDOFF_CLOSURE.md`.
<!-- SIGNALFORGE_FORECAST_OPPORTUNITY_HANDOFF_V1409_END -->

## Construction/Search rebuild foundation closure — v1.0.425

`CONSTRUCTION_SEARCH_REBUILD_FOUNDATION_DOCUMENTED_COMPLETE_ACCEPTED`

The replacement Construction/Search foundation is documented COMPLETE_ACCEPTED. The live workflow uses a granular 04a...04k Construction stage model, so no single existing stage record is relabelled as the overall Construction layer. Existing stage statuses are preserved; old-path records are explicitly non-authoritative for the current rebuild.

Overall Construction/Search rebuild status: `ACTIVE_UPDATE`.

Next gate: `DECLARE_PRESPECIFIED_HARD_SEARCH_CAP_POLICY_FROM_V1422_DISTRIBUTIONS`

## Construction/Search hard search-cap policy closure — v1.0.427

`CONSTRUCTION_SEARCH_HARD_CAP_POLICY_DOCUMENTED_COMPLETE_ACCEPTED`

The hard search-cap policy is documented COMPLETE_ACCEPTED for the replacement Construction/Search rebuild. Existing granular `04a...04k` stage records and statuses are preserved exactly. Overall Construction/Search remains ACTIVE_UPDATE.

No structure enumeration or candidate generation is authorized by this closure.

Next gate: `DEFINE_CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_AND_BUDGET_BINDING`

## Construction-native topology operator registry closure — v1.0.433

`CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_DOCUMENTED_COMPLETE_ACCEPTED`

The prospective Construction-native topology operator registry is documented COMPLETE_ACCEPTED. Sixteen bounded operators are accepted, four unbounded source families are explicitly excluded, and zero registered families remain unknown. The installed prospective core `search_topology_registry.py` is now workflow-bound by hash.

Overall Construction/Search remains ACTIVE_UPDATE. Candidate generation has not started.

Next gate: `BUILD_FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE`

## Forecast-conditioned bounded candidate-generator core closure — v1.0.435

`FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_DOCUMENTED_COMPLETE_ACCEPTED`

The prospective bounded candidate-generator core is documented COMPLETE_ACCEPTED after synthetic self-validation. The installed `bounded_candidate_generator.py` is workflow-bound by hash. All granular `04a...04k` stages and statuses remain unchanged.

Overall Construction/Search remains ACTIVE_UPDATE. Live candidate generation is not yet authorized.

Next gate: `BIND_BOUNDED_CANDIDATE_GENERATOR_TO_FROZEN_V1546_VALIDATORS`

## Diagonal distinct-strike frozen-grammar reconciliation — v1.0.438

`DIAGONAL_DISTINCT_STRIKE_FROZEN_GRAMMAR_RECONCILED_DOCUMENTED_COMPLETE_ACCEPTED`

v1437 isolated 16/512 frozen-grammar mismatches to same-strike call/put diagonals. The prospective topology registry and bounded generator now require distinct front/back strikes for diagonals. Calendars remain same-strike multi-time structures.

Post-reconciliation frozen parity is 512/512 across all 16 operators. No live current-date universe was used.

Next gate: `RUN_ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY`

## One-request current-date bounded Construction canary closure — v1.0.442

`ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_DOCUMENTED_COMPLETE_ACCEPTED`

The representative current-date MCHI canary is documented COMPLETE_ACCEPTED: 312 source contracts, 512 bounded candidates, 16/16 operator coverage, deterministic replay, zero duplicate keys, zero equal-strike diagonals, and 512/512 frozen v1.5.46 parity.

The prior frozen-binding checkpoint was resolved semantically as `diagonal_distinct_strike_frozen_grammar_reconciliation_v1439` rather than by a hard-coded record key.

Opportunity context remains pending generator consumption, so the 193-request population run remains unauthorized.

Next gate: `BIND_OPPORTUNITY_CHARACTERIZATION_CONTEXT_INTO_BOUNDED_SEARCH_SCHEDULING`

## Opportunity characterization context scheduler closure — v1.0.447

`OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_BINDING_DOCUMENTED_COMPLETE_ACCEPTED`

The Opportunity characterization-context scheduler binding is documented COMPLETE_ACCEPTED directly from the accepted v1443 behavioral result. v1444-v1446 closure attempts are not treated as predecessor authorities.

Forecast remains quantitative search authority. Opportunity remains deterministic characterization-context tiebreak input only. All granular 04-stage records and statuses are preserved exactly.

Next gate: `RECONCILE_193_REQUEST_BOUNDED_GENERATION_READINESS_FROM_CLOSED_OPPORTUNITY_CONTEXT_SCHEDULER`

## 193-request bounded generation readiness closure — v1.0.450

`POPULATION_193_REQUEST_BOUNDED_GENERATION_READINESS_DOCUMENTED_COMPLETE_ACCEPTED`

All 193 accepted current-date Construction requests are fully reconciled against the 168,416-contract option universe, five-horizon Forecast, Opportunity characterization context, bounded pool limits, and disk governance. Opportunity remains a deterministic tiebreak only and preserves operator membership and hard caps.

The population-wide bounded generation run is now authorized. Forecast-conditioned valuation and Execution/Fill remain unauthorized.

Next gate: `RUN_POPULATION_WIDE_193_REQUEST_BOUNDED_CONSTRUCTION_GENERATION`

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


## Stage artifact ledger

`HISTORICAL_STAGE_ARTIFACT_LEDGER.json` is the authoritative physical and
logical ledger for Stage 01-18 artifacts. Any accepted gate that creates,
promotes, relocates, re-encodes, supersedes, or changes retention of an
artifact must update this ledger in the same gate.
