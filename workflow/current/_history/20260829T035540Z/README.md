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

**Active next implementation:** build the forecast-conditioned multi-time
structure valuation canary.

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
