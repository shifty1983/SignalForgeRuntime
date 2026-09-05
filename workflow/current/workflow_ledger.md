# SignalForge Active Canonical Rebuild Ledger

<!-- SIGNALFORGE_20260710_HISTORICAL_PARETO_CANARY_BEGIN -->
## 2026-07-10 Historical Theoretical Pareto Retention - Accepted

Updated UTC: `2026-09-02T23:22:17.0052149Z`

- Decision: `SINGLE_DATE_HISTORICAL_THEORETICAL_PARETO_RETENTION_CANARY_ACCEPTED`
- Sole valuation authority: `artifacts/current_run/17_single_date_historical_valuation_v1445mftfiddaeccbambqw/valuation_2026_07_10_v1445mftfiddaeccbambqw.jsonl`
- Valuation input SHA-256: `b0d71f19f5be3f4aa7ce6baf3bf164a9c1c8f8d2d2025d897d118ee149ca1358`
- Production Pareto engine SHA-256: `9303d15786a4d625d5a34c0a2f7359a4119ca527fc094de3d8f245840dfcb85a`
- Input units / symbols / horizons / cohorts: `314,880 / 123 / 5 / 615`
- Retained / dominated / disposition total: `2,983 / 311,897 / 314,880`
- Front size min / median / p90 / max: `1 / 3 / 11 / 33`
- Retained by horizon: `5=365, 10=560, 20=646, 40=720, 60=692`
- Production operator coverage before / retained after: `16 / 16`
- Duplicate input/output keys, missing/extra dispositions, empty cohorts: `0 / 0 / 0 / 0 / 0`
- Dominance/objective/date-provenance failures: `0 / 0 / 0`
- Historical Expectancy filter/rank, SFE, execution metrics, scalar ranking, portfolio logic: `not used`
- Current/future-data contamination: `0 / 0`
- Deterministic replay: `true`
- Pareto output SHA-256: `e99d7a68127f84afcb056c798ee457c6839eec7bd74e9e398c22d61c08f5df9b`
- Evidence: `artifacts/current_run/17_single_date_historical_pareto_v1445mftfiddaeccbambqx/result_v1445mftfiddaeccbambqx.json`
- Next gate: `BIND_SINGLE_DATE_HISTORICAL_EXPECTANCY_SUPPORTING_EVIDENCE_TO_RETAINED_POPULATION`

This closes, documents, and accepts only theoretical Pareto retention.
Historical Expectancy annotation and Execution/Fill remain unexecuted.
<!-- SIGNALFORGE_20260710_HISTORICAL_PARETO_CANARY_END -->

<!-- SIGNALFORGE_20260710_HISTORICAL_VALUATION_CANARY_BEGIN -->
## 2026-07-10 Historical Forecast-Conditioned Valuation - Accepted

Updated UTC: `2026-09-02T23:15:44.3426386Z`

- Decision: `SINGLE_DATE_HISTORICAL_FORECAST_CONDITIONED_VALUATION_CANARY_ACCEPTED`
- Construction candidates/symbols: `62,976 / 123`
- Forecast horizons: `5,10,20,40,60`
- Candidate-horizon units: `314,880`
- Scenario nodes per unit / scenario valuations: `6 / 1,889,280`
- Duplicate candidate-horizon keys: `0`
- Missing candidates / candidate horizons: `0 / 0`
- Leg dispositions: `REPRICED=976,614`, `SETTLED_INTRINSIC=3,230,256`, `SETTLED_OTHER=0`
- Nonnegative IV boundary projections / failures: `5,124 / 0`
- Invalid/nonfinite results / formula failures: `0 / 0`
- Missing historical market anchors / current-IV anchor failures: `0 / 0`
- Current-date / future-data / wrong-date contamination: `0 / 0 / 0`
- Forecast -> scenario, Construction -> valuation, chain -> repricing provenance failures: `0`
- Deterministic replay: `true`
- Valuation output SHA-256: `b0d71f19f5be3f4aa7ce6baf3bf164a9c1c8f8d2d2025d897d118ee149ca1358`
- Evidence: `artifacts/current_run/17_single_date_historical_valuation_v1445mftfiddaeccbambqw/result_v1445mftfiddaeccbambqw.json`
- Pareto retention, Historical Expectancy filtering/ranking, SFE filtering, scalar ranking, Execution/Fill, incumbent actions, portfolio optimization, and orders: `not executed`
- Next gate: `RUN_SINGLE_DATE_HISTORICAL_THEORETICAL_PARETO_RETENTION_CANARY`

This closes, documents, and accepts only the bounded historical Valuation
canary. Pareto retention remains unexecuted pending explicit approval.
<!-- SIGNALFORGE_20260710_HISTORICAL_VALUATION_CANARY_END -->

<!-- SIGNALFORGE_20260710_SCENARIO_INTERFACE_RECONCILIATION_BEGIN -->
## 2026-07-10 Production Scenario Interface Binding - Accepted

Updated UTC: `2026-09-02T22:44:35.0259530Z`

- Decision: `EXPLICIT_DATE_HISTORICAL_SCENARIO_INTERFACE_ACCEPTED`
- Production scenario core: `src/signalforge/engines/valuation/forecast_conditioned_scenarios_v100.py`
- Production scenario core SHA-256: `95d7171faab952a3ea0f78621fa0f6c15ffc4f546be814390e4cb35cc84d5cdf`
- Accepted prospective adapter: `src/signalforge/engines/valuation/production_forecast_conditioned_scenarios_v100.py`
- Prospective adapter SHA-256: `2df0011709bef9f506064b0629c87a3082e0540e08feaabf15e03304f9e5859c`
- Explicit-date historical adapter: `src/signalforge/runtime/historical_replay/explicit_date_forecast_scenario_adapter_v100.py`
- Historical adapter SHA-256: `0ee33d7b2f8c4ab33f585396e108fd3f883ac04270b8250edeb309a1f02fd539`
- Old restriction: `ProductionForecastScenarioRequest.validate` requires the request date to equal `BOUND_FORECAST_DECISION_DATE = 2026-08-27`; the production mathematics core is date-agnostic.
- Prospective adapter changed: `false`
- Production scenario mathematics changed: `false`
- 2026-08-27 parity: `965/965`, exact input and field-level distribution equality
- 2026-08-27 current/historical canonical scenario SHA-256: `2a54736758ed3f3e3978a08b92a68d480a8b4464f4b2b4eb1e313c9a93b6ce0c`
- 2026-07-10 interface binding: `965 rows / 193 symbols / horizons 5,10,20,40,60 / 5,790 nodes`
- 2026-07-10 scenario SHA-256: `d6421ba4da574bb4a63ec6df172cd0f90d8e9a379656b2a76aaec6c3819cd79b`
- Current/future-data contamination: `0`
- Deterministic replay: `true`
- Nonnegative scenario-IV boundary and disposition/settlement modules: `unchanged; not executed in this scenario-only gate`
- Structure Valuation, Pareto retention, Execution/Fill, portfolio allocation, and orders: `not executed`
- Evidence: `artifacts/current_run/17_reconcile_scenario_interface_v1445mftfiddaeccbambqv/result_v1445mftfiddaeccbambqv.json`
- Next gate: `RUN_SINGLE_DATE_HISTORICAL_FORECAST_CONDITIONED_VALUATION_CANARY`

This closes, documents, and accepts only the explicit-date historical scenario
interface. It does not accept or execute Valuation.
<!-- SIGNALFORGE_20260710_SCENARIO_INTERFACE_RECONCILIATION_END -->

<!-- SIGNALFORGE_20260710_UPSTREAM_AUTHORITY_RECONCILIATION_BEGIN -->
## 2026-07-10 Historical Upstream Authorities - Independently Accepted

Updated UTC: `2026-09-02T22:08:19.4384659Z`

Provenance chain:

`Forecast accepted -> Opportunity independently accepted -> July-10 option-chain authority independently accepted -> Construction revalidated accepted`

### Opportunity authority

- Status: `INDEPENDENTLY_ACCEPTED`
- Original result: `artifacts/current_run/17_single_date_historical_opportunity_v1445mftfiddaeccbambqs/result_v1445mftfiddaeccbambqs.json`
- Original contract: `artifacts/current_run/17_single_date_historical_opportunity_v1445mftfiddaeccbambqs/contract_v1445mftfiddaeccbambqs.json`
- Output SHA-256: `3badd4c3e1420ba1caf1ede81e6f650675b0f10aab78de722e5d1ede126b156b`
- Deterministic replay SHA-256: `3badd4c3e1420ba1caf1ede81e6f650675b0f10aab78de722e5d1ede126b156b`
- Rows/symbols/horizons: `965 / 193 / 5`
- Horizons: `5,10,20,40,60`
- Duplicate keys / formula failures: `0 / 0`
- Forecast -> Opportunity provenance failures: `0`
- SFE and Historical Expectancy live filters: `not used`
- Construction, Valuation, portfolio, and orders in Opportunity gate: `not executed`
- Original tests: `7/7 passed`

### July-10 option-chain authority

- Status: `INDEPENDENTLY_ACCEPTED_SUPERSEDING_STALE_COUNT_EXPECTATION`
- Preserved original result: `CURRENT_OPTION_CHAIN_20260710_BLOCKED`
- Preserved original blocker: `symbol_result_count_mismatch`
- Exact cause: the post-materialization guard still compared 123 results to stale `EXPECTED_SYMBOLS=193`, although the historical request population had already been correctly bound to 123.
- Superseding rule: `193 requested symbols != required physical chain coverage`
- Authority rule: `123 physically available option-chain symbols are authoritative; 70 unavailable symbols remain explicit missing-chain evidence`
- Physical symbols / missing symbols: `123 / 70`
- Contracts: `157,920`
- Output SHA-256: `f577e4ea253eb4a487b97831f09c9315a088eb77985fd663c47041c5d85d9af5`
- Canonical source: `data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/options_data/thetadata_option_normalized_authority_v1576`
- Wrong dates / future timestamps / expired contracts / duplicate IDs: `0 / 0 / 0 / 0`
- Padding / fabricated contracts: `0 / 0`
- The old failure is superseded as a stale count expectation; it is not a physical-data failure.

### Construction revalidation

- Status: `REVALIDATED_ACCEPTED`
- Existing candidates revalidated; candidates regenerated: `false`
- Requests / candidates: `123 / 62,976`
- Candidates per request: `512`
- Global operators: `16`
- Duplicate candidate keys: `0`
- Frozen validation: `62,976 / 62,976`
- Opportunity -> Construction provenance failures: `0`
- Candidate output SHA-256: `4eae44bd6657c5e12dee346fa39417c4e7f6781ef3ac51e9f09c6384822b7104`
- Reconciliation evidence: `artifacts/current_run/17_reconcile_historical_authorities_v1445mftfiddaeccbambqu/reconciliation_result_v1445mftfiddaeccbambqu.json`
- Valuation remains unexecuted and blocked pending explicit approval.
- Next gate: `RUN_SINGLE_DATE_HISTORICAL_FORECAST_CONDITIONED_VALUATION_CANARY`
<!-- SIGNALFORGE_20260710_UPSTREAM_AUTHORITY_RECONCILIATION_END -->

<!-- SIGNALFORGE_SINGLE_DATE_HISTORICAL_CONSTRUCTION_CANARY_BEGIN -->
## Single-Date Historical Construction Canary - Accepted

Updated UTC: `2026-09-02T21:58:57.6867749Z`

- Decision: `SINGLE_DATE_HISTORICAL_CONSTRUCTION_CANARY_ACCEPTED`
- Decision date: `2026-07-10`
- Opportunity rows/symbols/horizons: `965 / 193 / 5`
- Point-in-time option contracts: `157,920`
- Physical option-chain symbols: `123`
- Missing option-chain symbols preserved: `70`
- Fabricated contracts: `0`
- Construction requests: `123`
- Candidates: `62,976` (`512` per request)
- Global operators: `16`
- Per-request operator coverage: `14-16`
- Duplicate candidate keys: `0`
- Frozen validated candidates: `62,976`
- Frozen validation failures: `0`
- Deterministic replay: `true`
- Bounded search only: `true`
- Opportunity -> Construction physical provenance: `true`
- Valuation, Execution/Fill, portfolio allocation, and orders: `not executed`
- Evidence: `artifacts/current_run/17_single_date_historical_construction_v1445mftfiddaeccbambqt/result_v1445mftfiddaeccbambqt.json`
- Output SHA-256: `4eae44bd6657c5e12dee346fa39417c4e7f6781ef3ac51e9f09c6384822b7104`
- Adapter SHA-256: `51a98659548d419dbb86892c6f7ded1c543bb68461d430aa532d15979d4cabd3`
- Next gate: `RUN_SINGLE_DATE_HISTORICAL_FORECAST_CONDITIONED_VALUATION_CANARY`

This closes, documents, and accepts only the bounded historical Construction
canary. Valuation remains unstarted pending explicit approval.
<!-- SIGNALFORGE_SINGLE_DATE_HISTORICAL_CONSTRUCTION_CANARY_END -->

<!-- SIGNALFORGE_ACTIVE_WORKFLOW_STATUS_BEGIN -->
## Active Workflow Status

```text
coverage    : through 2026-08-27
accepted    : through 05 Construction
next gate   : RUN_FORECAST_CONDITIONED_VALUATION
```

### Stage status

- 01A FRED Weekly State: ACCEPTED
- 01B1 Current Asset Behavior: ACCEPTED
- 01B2 Full-Calendar Regime Date Map: ACCEPTED
- 01B3 Historical Asset Behavior: ACCEPTED
- 01C Historical Option State: ACCEPTED
- 01D Unified State Feature History: ACCEPTED
- 02 Forecast frozen v1.4.8: ACCEPTED
- 03 Opportunity v1.5.19: ACCEPTED (OPPORTUNITY_V1519_READY)
- 04 Strategy-family eligibility: ACCEPTED HISTORICAL ARTIFACT — NOT LIVE AUTHORITY
- 05 Construction: ACCEPTED (STAGE_05_CONSTRUCTION_DOCUMENTED_COMPLETE_ACCEPTED)
- Forecast-conditioned valuation: NEXT
- Execution / fill: WAITING
- Historical expectancy / supporting evidence: WAITING
- Ranking / selection / portfolio: WAITING

### 05 Construction accepted evidence

- Decision date: 2026-08-27
- Requests: 193 / 193 passed
- Candidates: 98,816
- Candidates per request: 512 / 512 / 512 min/median/max
- Global operators: 16
- Per-request operator coverage: 14–16
- Requests with 14 operators: 7
- Missing operators on those 7 requests: `long_call_butterfly`, `long_put_butterfly` only
- Requests missing any non-butterfly operator: 0
- Duplicate candidate keys: 0
- Frozen-valid candidates: 98,816
- Frozen-invalid candidates: 0
- Frozen parity: 1.000000
- Validation candidate-key binding: FULL
- Validation candidate-key sequence equal: true
- Strategy-family eligibility authority: false
- Historical expectancy search input: false
- Old Stage 04 strategy mapping used: false
- Full Cartesian materialization: false
- Frozen population: `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\construction_population_freeze_v1445mfk`
- Freeze manifest: `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\construction_population_freeze_v1445mfk\construction_population_freeze_manifest_v1445mfk.json`
- Freeze manifest SHA256: `9787c0c6fe284317c2ddee7d6a1e673b1ff7f53aa55101989062b3c13bec63a6`
- Construction core SHA256: `0e4e9b06b2e4ac33854672bfdb20dc96e4473041e1e24daecb2ca4b76851ea70`
- v1451 population runner SHA256: `4faaedc36df848eef57fb8498a20715a71b5b9bee7ceebe80469674e2ad28567`
- Tracker update: 2026-09-01T06:05:08.898308+00:00

The managed block above is the active structural workflow state. Older narrative
below is retained only as historical workflow context.

<!-- SIGNALFORGE_ACTIVE_WORKFLOW_STATUS_END -->

```text
tracker     : workflow/current
run files   : artifacts/current_run
canonical   : data/canonical
universe    : 193 symbols
excluded    : GLDM
coverage    : through 2026-08-27
next gate   : RUN_05_CONSTRUCTION
```

## Tracker rule

This ledger records only physically proven workflow gates.

A failure that occurs only while writing tracking metadata does not invalidate
an upstream data artifact that has already passed its physical validation.

No parallel historical/current tracker is used.

## Accepted gates

- 00 Data acquisition: ACCEPTED
  - decision: DATA_ACQUISITION_READY
  - coverage: through 2026-08-27
- 00 Data validation: ACCEPTED
  - decision: DATA_ACQUISITION_AND_VALIDATION_CLOSED
- 00 Options incremental normalization: ACCEPTED
  - decision: OPTION_DATASET_INCREMENTAL_READY_FOR_STATE
  - coverage: through 2026-08-27
- 00D State-source compatibility materialization: ACCEPTED
  - decision: INCREMENTAL_STATE_COMPATIBILITY_SOURCES_READY
  - v1.0.43 materialization succeeded physically
  - later KeyError was tracker-only

## 00D physical acceptance

### FRED staged source

```text
path              : artifacts/current_run/00_sources/fred/signalforge_fred_regime_pipeline.json
regime rows       : 76
terminal date     : 2026-08-27
tail parity dates : 18
tail mismatches   : 0
August surface    : 2026-08-24 -> 2026-08-27
```

### Market staged source

```text
path                    : artifacts/current_run/00_sources/market_price/signalforge_qc_replay_market_price_behavior_input.json
rows                    : 254,179
symbols                 : 193
dates                   : 1317
terminal date           : 2026-08-27
duplicate symbol/dates  : 0
GLDM present            : no
historical deficit dates: 2
historical min symbols  : 192
historical max symbols  : 193
2026-08-25 rows         : 193
2026-08-26 rows         : 193
2026-08-27 rows         : 193
```

Historical Market availability gaps are preserved. Missing historical bars are
not fabricated.

## Active rebuild sequence

```text
01A FRED Weekly State                         ACCEPTED
01B1 Market Asset Behavior State              ACCEPTED
01B2 Full-calendar Regime Date Map            ACCEPTED
01B3 Historical Asset Behavior/Regime History ACCEPTED
01C Historical Option State                   NEXT
01D Unified State Feature History             WAITING
02 Forecast - frozen v1.4.8                   WAITING
03 Opportunity - v1.5.19                      WAITING
04 Strategy-family eligibility                ACCEPTED
05 Construction                               NEXT
06 Outcomes                                   WAITING
07 Expectancy                                 WAITING
08 Ranking / selection / portfolio            WAITING
```

## State source contracts

FRED State consumes:

```text
artifacts/current_run/00_sources/fred/
signalforge_fred_regime_pipeline.json
```

Market/Behavior State consumes:

```text
artifacts/current_run/00_sources/market_price/
signalforge_qc_replay_market_price_behavior_input.json
```

Historical Option State consumes the repaired normalized ThetaData authority,
not the legacy flat option execution-features file:

```text
data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/
options_data/thetadata_option_normalized_authority_v1576
```

## Required workflow update rule

After each accepted stage, update exactly these three surfaces:

```text
workflow/current/workflow_contract.json
workflow/current/workflow_ledger.md
artifacts/current_run/workflow_manifest.json
```

Do not create a second workflow tracker.

## Current resume point

01A through 01B3 are physically accepted.

Current resume point: run 01C Historical Option State from the repaired normalized ThetaData authority.


<!-- SIGNALFORGE_01A_FRED_WEEKLY_ACCEPTED -->
## 01A FRED Weekly State accepted

    decision               : READY_FOR_DOWNSTREAM_USE
    dates                  : 1317
    range                  : 2021-06-01 .. 2026-08-27
    chronology violations  : 0
    build failures         : 0
    sha256                 : 7ccc7ff821cdc4442c4dcbc855fa742aa9dbb513e5dbfae854f13429fb904bef
    next gate              : RUN_05_CONSTRUCTION


<!-- SIGNALFORGE_01B1_ASSET_BEHAVIOR_ACCEPTED -->
## 01B1 Market Asset Behavior State accepted

    decision            : ASSET_BEHAVIOR_STATE_READY
    research symbols    : 193
    GLDM                : excluded
    observed symbols    : 193
    ready symbols       : 193
    skipped symbols     : 0
    blockers            : 0
    source through      : 2026-08-27
    sha256              : eca37f6d04debf303a9d0e777619732fc9c98d18eda096c48cf185f748ff37f5
    next gate           : RUN_05_CONSTRUCTION


<!-- SIGNALFORGE_01B2_REGIME_MAP_ACCEPTED -->
## 01B2 Full-Calendar Regime Date Map accepted

    decision                    : READY_FOR_HISTORICAL_BEHAVIOR
    target dates                : 1317
    mapped dates                : 1317
    range                       : 2021-06-01 .. 2026-08-27
    unmatched dates             : 0
    weekly context failures     : 0
    accepted overlay mismatches : 0
    chronology violations       : 0
    sha256                      : 1d6350fe72befe2787aacf1d8e249a47e21a8a5973cc6e0ef83d30cff33caa6d
    next gate                   : RUN_05_CONSTRUCTION


<!-- SIGNALFORGE_01B3_NATIVE_CONTRACT_ACCEPTED -->
## 01B3 Historical Asset Behavior accepted

    decision                   : HISTORICAL_ASSET_BEHAVIOR_READY
    native normalizer ready    : true
    native blockers            : 0
    Market source rows         : 254179
    Asset Behavior rows        : 254181
    behavior grid expansion    : 2
    symbols                    : 193
    dates                      : 1317
    rows per date              : 193
    range                      : 2021-06-01 .. 2026-08-27
    duplicate symbol/dates     : 0
    GLDM                       : excluded
    Regime rows                : 64
    Option by-product rows     : 0
    semantics                  : complete symbol x decision-date behavior grid
    sha256                     : 5f1061f90888832d51aee4ea8ed63271181a2f5ebfa03aa89286a79b95f45343
    next gate                  : RUN_05_CONSTRUCTION

accepted through: 04_strategy_family_eligibility

## Production valuation capability acceptance — 1.0.445mftfe

Decision: `PRODUCTION_REPRICING_AND_FORECAST_SCENARIO_CAPABILITIES_DOCUMENTED_ACCEPTED`

This entry documents two accepted **internal Construction/Search valuation
capabilities**. It does not create a new top-level workflow stage and it does
not mark full Forecast-conditioned structure valuation complete.

### Production mark-to-market repricing — ACCEPTED

- proven kernel SHA-256:
  `c4683daa327439493fedde6fa05436ccfe83a5d3c6b7f67d5a84b62c3b1bc3ce`
- production adapter SHA-256:
  `0e120a991ab60b544f51ceccd0bd212eaa9a4beef606fd8e7781e76981ea9cb4`
- direct kernel parity:
  `5/5`
- zero-forward market anchor reconstruction: `True`
- expiry-crossing settlement signaling: `True`
- role: internal Construction/Search valuation capability

### Production Forecast-conditioned multi-time scenarios — ACCEPTED

- frozen Forecast SHA-256:
  `1258eaa0f5ad5dc6d3a48783a03b1ed14283dd484632e3684ca878244b33efff`
- scenario core SHA-256:
  `95d7171faab952a3ea0f78621fa0f6c15ffc4f546be814390e4cb35cc84d5cdf`
- production adapter SHA-256:
  `2df0011709bef9f506064b0629c87a3082e0540e08feaabf15e03304f9e5859c`
- canary symbol: `AAXJ`
- horizons: `(5, 10, 20, 40, 60)`
- input parity: `5/5`
- distribution parity: `5/5`
- deterministic distribution replay:
  `5/5`
- probability sums equal 1:
  `5/5`
- unique scenario IDs:
  `5/5`
- path parity:
  `15/15`
- deterministic path replay:
  `15/15`
- role: internal Construction/Search valuation capability

### Locked semantic boundaries

- Forecast remains quantitative authority.
- `forecast.*` scalar values are scenario inputs.
- `auxiliary.target_diagnostics.*` is calibration/provenance metadata only.
- skew/term Forecast scenario descriptors are **not** contract-specific IV.
- physical surface coordinates remain deferred to contract-specific
  structure-valuation/repricing binding.
- repricing does not own scenario generation.
- scenario generation does not own structure valuation.
- Execution/Fill has not started.
- historical expectancy is not a live structure selector.
- Strategy Family Eligibility is not live authority.
- full Forecast-conditioned valuation remains `ACTIVE_UPDATE`.

Top-level workflow next gate remains:
`RUN_FORECAST_CONDITIONED_VALUATION`

Active valuation sub-gate:
`PROMOTE_FORECAST_CONDITIONED_STRUCTURE_VALUATION_TO_PRODUCTION_CORE`

Closure evidence:
`C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\07_document_accept_production_valuation_capabilities_v1445mftfe\document_accept_production_valuation_capabilities_result_v1445mftfe.json`

<!-- SIGNALFORGE_FULL_FORECAST_CONDITIONED_VALUATION_ACCEPTANCE_V1445MFTFIDDAEB -->
## Full Forecast-conditioned valuation capability — ACCEPTED

- Decision: `FULL_FORECAST_CONDITIONED_VALUATION_CAPABILITY_DOCUMENTED_ACCEPTED`
- Evidence: `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\07_bounded_end_to_end_forecast_conditioned_valuation_canary_v1445mftfiddaea\bounded_end_to_end_forecast_conditioned_valuation_canary_result_v1445mftfiddaea.json`
- Accepted internal capability chain:
  `Forecast scenario -> physical scenario surface -> contract-specific scenario IV -> market-anchored repricing -> structure valuation -> payoff-distribution metrics`
- Bounded end-to-end canary: `AAXJ`, horizon `5`, `6` scenarios, probability sum `1.0`.
- Deterministic scenario replay: `True`
- Deterministic aggregate metrics: `True`
- Construction population valued: `False`
- Candidate ranking / theoretical Pareto retention: `False`
- Execution / Fill: `False`
- Portfolio Allocation: `False`
- Historical expectancy as primary selector: `False`
- Strategy Family Eligibility: `False`
- Top-level stage created: `False`
- Accepted through top-level stage: `05 Construction`
- Workflow top-level gate remains: `RUN_FORECAST_CONDITIONED_VALUATION`
- Internal valuation next gate: `BIND_FROZEN_98816_CONSTRUCTION_POPULATION_TO_FORECAST_CONDITIONED_VALUATION`

<!-- SIGNALFORGE_20260710_HISTORICAL_INCUMBENT_POSITION_AUTHORITY_BEGIN -->
## 2026-07-10 Historical Incumbent Position Authority - Accepted Structural Seed

Updated UTC: `2026-09-02T23:59:00Z`

- Decision: `REPLAY_SEED_INITIALIZATION_ACCEPTED_FOR_SINGLE_DATE_STRUCTURAL_CANARY`
- Observed historical incumbent authority: `false`
- Reason: no independently accepted July 10 incumbent or carried portfolio state was found in workflow/provenance or historical replay artifacts.
- `REPLAY_SEED_INITIALIZATION`: `required`
- Seed incumbent count: `0`
- Seed positions: `[]`
- Zero incumbents are a replay initialization assumption, not observed historical broker truth.
- Current Alpaca state used: `false`
- Historical capital invented: `false`
- Historical performance evidence: `false`
- Portfolio optimization executed: `false`
- Order handoff executed: `false`
- Later full walk-forward rule: incumbents must come from prior replay allocations/transitions, not repeated zero resets.
- Accepted execution/fill provenance: `artifacts/current_run/17_single_date_historical_execution_fill_v1445mftfiddaeccbambqz/execution_fill_2026_07_10_v1445mftfiddaeccbambqz.jsonl`
- Accepted execution/fill SHA-256: `0d63ed6954dff535155b1ce083f7f076871180b790c16f5869d249b11360c28c`
- Seed contract: `artifacts/current_run/17_reconcile_20260710_historical_incumbent_position_authority_v1445mftfiddaeccbambrs/contract_v1445mftfiddaeccbambrs.json`
- Seed contract SHA-256: `9840555e75c19b48202a25e7c4538b355c83869c400e185a3836240ad0e68fc4`
- Seed evidence: `artifacts/current_run/17_reconcile_20260710_historical_incumbent_position_authority_v1445mftfiddaeccbambrs/replay_seed_initialization_2026_07_10_v1445mftfiddaeccbambrs.json`
- Seed evidence SHA-256: `5a0b116625152a951a9acf53a5c3c01bb7593668dac3cb49b41b1f9259d3df15`
- Blocker count: `0`
- Next gate: `RUN_SINGLE_DATE_HISTORICAL_INCUMBENT_ACTION_STRUCTURAL_CANARY`

This closes, documents, and accepts only the zero-incumbent replay seed for the
single-date structural canary. It does not establish historical broker truth,
execute portfolio optimization, or authorize order handoff.
<!-- SIGNALFORGE_20260710_HISTORICAL_INCUMBENT_POSITION_AUTHORITY_END -->

<!-- SIGNALFORGE_FORWARD_STATUS_BEGIN -->
<!-- SIGNALFORGE_EXISTING_POSITION_ACTION_GENERATION_MODEL_BASIS_BEGIN -->
<!-- SIGNALFORGE_EXISTING_POSITION_ACTION_GENERATOR_BEGIN -->
<!-- SIGNALFORGE_20260710_HISTORICAL_INCUMBENT_ACTION_CANARY_BEGIN -->
## 2026-07-10 Historical Incumbent Action Structural Canary - Accepted

Updated UTC: `2026-09-02T23:59:00Z`

- Decision: `SINGLE_DATE_HISTORICAL_INCUMBENT_ACTION_STRUCTURAL_CANARY_ACCEPTED`
- Incumbent input count / action count / fabricated action count: `0 / 0 / 0`
- Replay seed: `REPLAY_SEED_INITIALIZATION`
- Current Alpaca state used: `false`
- Historical capital invented: `false`
- Accepted new-entry population before / after: `2,983 / 2,983`
- New-entry population SHA-256: `0d63ed6954dff535155b1ce083f7f076871180b790c16f5869d249b11360c28c`
- Duplicate / missing action keys: `0 / 0`
- Current / future-data contamination: `0 / 0`
- Deterministic replay: `true`
- Ranking, Portfolio Re-Optimization, and Order Handoff: `not executed`
- Evidence: `artifacts/current_run/17_single_date_historical_incumbent_action_structural_canary_v1445mftfiddaeccbambrv/result_v100.json`
- Evidence SHA-256: `28d0c98e9b340b41c3509d1018826825bb1ad511d3464686059d31ce5e7d09dc`
- Production engine SHA-256: `8e8995c5254752fd09eed4c3da2e0a5fa082e1bea904cfb1f69c359f54ead76e`
- Next gate: `DEFINE_HISTORICAL_REPLAY_ACCOUNT_CAPITAL_INITIALIZATION_CONTRACT`

This closes, documents, and accepts only the zero-incumbent structural canary.
No incumbent action was fabricated, and no portfolio or order logic was run.
<!-- SIGNALFORGE_20260710_HISTORICAL_INCUMBENT_ACTION_CANARY_END -->

## Existing-Position Action Generator - Accepted Prospective Core

Updated UTC: `2026-09-02T23:59:00Z`

- Decision: `EXISTING_POSITION_ACTION_GENERATOR_BUILT_DOCUMENTED_COMPLETE_ACCEPTED`
- Production engine: `src/signalforge/engines/portfolio_construction/existing_position_action_generator_v100.py`
- Production engine SHA-256: `8e8995c5254752fd09eed4c3da2e0a5fa082e1bea904cfb1f69c359f54ead76e`
- Supported actions: `HOLD, CLOSE, REDUCE, ROLL, DEFEND, RESTRUCTURE, REPLACE`
- Forecast-conditioned valuation ownership preserved: `true`
- Execution/Fill ownership preserved: `true`
- HOLD priority: `false`
- Ownership priority: `false`
- Historical cost basis selection authority: `false`
- Ranking/selection, Portfolio Re-Optimization, and Order Handoff: `not executed`
- Zero-incumbent invariant: `incumbent_count=0 -> incumbent_action_count=0 -> fabricated_incumbent_action_count=0`
- Focused tests: `6/6 passed`
- Historical incumbent-action canary: `not executed`
- Next gate: `RUN_SINGLE_DATE_HISTORICAL_INCUMBENT_ACTION_STRUCTURAL_CANARY`

This closes, documents, and accepts the prospective production generator only.
It does not execute the historical canary or authorize Portfolio Re-optimization.
<!-- SIGNALFORGE_EXISTING_POSITION_ACTION_GENERATOR_END -->

## Existing-Position Action Generation Model Basis - Accepted

Updated UTC: `2026-09-02T23:59:00Z`

- Decision: `EXISTING_POSITION_ACTION_GENERATION_MODEL_BASIS_DOCUMENTED_COMPLETE_ACCEPTED`
- Pre-existing production incumbent-action engine found: `false`
- Production position source validator treated as action engine: `false`
- Model basis: `artifacts/current_run/14_existing_position_action_generation_model_basis_v1445mftfiddaeccbambrt/existing_position_action_generation_model_basis_v100.json`
- Model-basis SHA-256: `8d34eb03d033eb39a76b4294744ee1567a65aa971e42b43b8dd47d3d4c7acfa3`
- Supported actions: `HOLD, CLOSE, REDUCE, ROLL, DEFEND, RESTRUCTURE, REPLACE`
- Liquidation baseline: `CURRENT_EXECUTABLE_LIQUIDATION_VALUE`
- HOLD priority: `false`; HOLD is affirmative only
- Incumbent ownership priority: `false`
- Historical cost basis selection authority: `false`; accounting/PnL evidence only
- Historical Expectancy/SFE filtering or ranking: `not used`
- Portfolio optimization/order generation: `not executed`
- Zero-incumbent invariant: `incumbent_count=0 -> incumbent_action_count=0`; fabricated incumbent actions `0`
- Next gate: `BUILD_EXISTING_POSITION_ACTION_GENERATOR`

Focused contract tests: `3 passed`.
This closes, documents, and accepts the model basis only. The full production
engine and historical incumbent-action canary remain unimplemented/unrun.
<!-- SIGNALFORGE_EXISTING_POSITION_ACTION_GENERATION_MODEL_BASIS_END -->

<!-- SIGNALFORGE_FORWARD_STATUS_BEGIN -->
## Current Prospective Forward-Rebuild Status

**Updated UTC:** `2026-09-02T03:00:19.750199Z`  
**Governance:** `CLOSE -> DOCUMENT -> MARK ACCEPTED -> ADVANCE`  
**Accepted new-entry path through:** `09_EXECUTION_FILL`  
**Next gate:** `BUILD_EXISTING_POSITION_ACTION_GENERATOR`

### Active stage status

- `01_STATE`: **COMPLETE_PRESERVED**
- `02_FORECAST`: **COMPLETE_ACCEPTED**
- `03_OPPORTUNITY`: **COMPLETE_ACCEPTED**
- `04_STRATEGY_FAMILY_ELIGIBILITY`: **RETIRED_NOT_IN_LIVE_PATH**
- `05_CONSTRUCTION_SEARCH`: **COMPLETE_ACCEPTED**
- `06_FORECAST_CONDITIONED_VALUATION`: **COMPLETE_ACCEPTED**
- `07_THEORETICAL_PARETO_RETENTION`: **COMPLETE_ACCEPTED**
- `08_HISTORICAL_EXPECTANCY_EVIDENCE`: **COMPLETE_ACCEPTED_SUPPORTING_ONLY**
- `09_EXECUTION_FILL`: **COMPLETE_ACCEPTED_FOR_PAPER_STRUCTURAL_MODEL**
- `10_EXISTING_POSITION_ACTION_GENERATION`: **MODEL_BASIS_ACCEPTED_ENGINE_NEXT**
- `11_PORTFOLIO_REOPTIMIZATION`: **WAITING_ON_EXISTING_POSITION_ACTION_GENERATION**
- `12_ENTRY_TRANSITION_EXIT_ORDER_CONTRACT`: **WAITING**
- `13_INTEGRATED_HISTORICAL_WALK_FORWARD`: **WAITING**
- `14_HOLDOUT_STRESS_RUNTIME_PARITY`: **WAITING**

### Execution / Fill — accepted structural model

Execution/Fill is now **modeled and COMPLETE_ACCEPTED for paper progression**.

- deterministic marketable quoted friction: **MODELED_ACCEPTED**
- fill probability: **MODELED_STRUCTURAL_PRIOR**
- slippage: **MODELED_STRUCTURAL_PRIOR**
- capacity: **MODELED_SOFT_LIQUIDITY_PRESSURE_PRIOR**
- partial-fill risk: **MODELED_STRUCTURAL_PRIOR**
- legging risk: **MODELED_STRUCTURAL_PRIOR**
- fill-dependence central prior: `INDEPENDENCE`
- dependence uncertainty: `FRECHET_BOUNDS`
- paper empirical calibration: **PENDING**
- live empirical calibration: **PENDING**
- empirical execution truth claimed: **FALSE**
- live capital authority: **FALSE**
- live order routing authority: **FALSE**

The model is `STRUCTURAL_PRIOR_NOT_EMPIRICALLY_CALIBRATED`.

Paper observations are the required calibration stream. Lack of empirical
calibration no longer means the execution components are unmodeled; it means
the explicit priors still require calibration.

### Sequencing lock

Next:

```text
Execution / Fill
  -> Existing-position Action Generation
  -> Incumbent + New-entry common valuation
  -> Portfolio Re-Optimization
  -> Allocated Paper Order Intent
```

Do not run `bambpt` before incumbent action generation.
<!-- SIGNALFORGE_FORWARD_STATUS_END -->

<!-- SIGNALFORGE_INCUMBENT_SOURCE_RECONCILIATION_BEGIN -->
## Incumbent Source Semantic Reconciliation

Updated UTC: `2026-09-02T03:24:00.457282Z`

The prior `bambpx` source selection is **SUPERSEDED**.

Rejected false authority:
`artifacts/current_run/07_bounded_end_to_end_forecast_conditioned_valuation_canary_v1445mftfiddaea/bounded_end_to_end_forecast_conditioned_valuation_canary_result_v1445mftfiddaea.json`

Reason:
This is a valuation canary/result artifact, not a current account/holdings
position snapshot. Valuation/Construction/candidate/canary artifacts are
explicitly ineligible as incumbent authority.

Current incumbent source status:
**CURRENT_INCUMBENT_SOURCE_NOT_BOUND**

Next gate:
`BIND_CURRENT_INCUMBENT_POSITION_SOURCE_CONTRACT`

Portfolio Re-Optimization remains blocked until incumbent state is either:
1. bound from an authoritative current positions/account snapshot, or
2. authoritatively proven to contain zero open incumbents.
<!-- SIGNALFORGE_INCUMBENT_SOURCE_RECONCILIATION_END -->

<!-- SIGNALFORGE_INCUMBENT_SOURCE_CONTRACT_BEGIN -->
## Current Incumbent Position Source Contract

Updated UTC: `2026-09-02T03:27:37.422198Z`

Status: **CONTRACT_BOUND_SNAPSHOT_REQUIRED**

Canonical source:
`C:\Users\02011715\Documents\SignalForgeRuntime\runtime\current_positions\signalforge_current_incumbent_positions_v100.json`

Source contract:
`C:\Users\02011715\Documents\SignalForgeRuntime\workflow\current\current_incumbent_position_source_contract.json`

Snapshot schema:
`C:\Users\02011715\Documents\SignalForgeRuntime\workflow\current\current_incumbent_position_snapshot_schema.json`

Missing snapshot does **not** mean zero incumbents.

An authoritative zero-incumbent state requires the canonical snapshot to exist
and contain:

```json
"positions": []
```

written by the paper broker/account adapter or another explicitly authorized
current-account snapshot writer.

Forward incumbent action economics use:
`CURRENT_EXECUTABLE_LIQUIDATION_VALUE`

Historical entry cost/cost basis is preserved only for accounting and PnL
attribution; it is not forward action-selection authority.

Next gate:
`MATERIALIZE_CURRENT_INCUMBENT_POSITION_SNAPSHOT`
<!-- SIGNALFORGE_INCUMBENT_SOURCE_CONTRACT_END -->

<!-- SIGNALFORGE_ALPACA_POSITION_SNAPSHOT_BEGIN -->
## Alpaca Paper Current-Position Snapshot

Updated UTC: `2026-09-02T15:34:20.233563Z`

Broker: **Alpaca**  
Environment: **PAPER**  
Trading API host: `https://paper-api.alpaca.markets`  
Snapshot status: **MATERIALIZED_AUTHORITATIVE_ZERO_INCUMBENTS**

Canonical snapshot:
`C:\Users\02011715\Documents\SignalForgeRuntime\runtime\current_positions\signalforge_current_incumbent_positions_v100.json`

Snapshot SHA-256:
`228f03bec997568ae124b53697447e4cc5c7870235961a6c0ad350e8abae0ebc`

Open Alpaca position count:
`0`

Option contract-position count:
`0`

Multi-leg structure inference executed:
**FALSE**

An empty Alpaca `/v2/positions` response is authoritative zero incumbents.

A nonempty response is captured contract-for-contract. Option legs are not
grouped into spreads/condors/calendars merely from coincidence in the account;
their SignalForge structure/order provenance must be reconciled first.

Next gate:
`CLOSE_ZERO_INCUMBENT_ACTION_GENERATION_AND_ADVANCE_TO_PORTFOLIO_REOPTIMIZATION`
<!-- SIGNALFORGE_ALPACA_POSITION_SNAPSHOT_END -->

<!-- SIGNALFORGE_ZERO_INCUMBENT_ACTION_CLOSURE_BEGIN -->
## Existing-Position Action Generation - Zero-Incumbent Closure

Updated UTC: `2026-09-02T15:37:58.883166Z`

Phase 12 status: **COMPLETE_ACCEPTED_ZERO_INCUMBENTS**

Authoritative broker state:
- broker: `ALPACA`
- environment: `PAPER`
- open position count: `0`
- canonical snapshot: `C:\Users\02011715\Documents\SignalForgeRuntime\runtime\current_positions\signalforge_current_incumbent_positions_v100.json`
- canonical snapshot SHA-256: `228f03bec997568ae124b53697447e4cc5c7870235961a6c0ad350e8abae0ebc`

The required action vocabulary remains:

`HOLD / CLOSE / REDUCE / ROLL / DEFEND / RESTRUCTURE / REPLACE`

For this decision snapshot, zero action candidates are generated because the
authoritative current incumbent population is empty.

This is not a default HOLD decision and does not waive incumbent neutrality.
If a future Alpaca snapshot contains positions, the incumbent action generator
must run before Portfolio Re-Optimization.

Phase 13 - Portfolio Re-Optimization: **NEXT**

Current Phase 13 input:
- incumbent action candidates: `0`
- execution-modeled new-entry candidate-horizon units: `3947`

Legacy `bambpt` portfolio package:
**SUPERSEDED_NOT_AUTHORIZED**

Reason:
it predates the completed probabilistic Execution model and the authoritative
Alpaca incumbent-state contract.

Next gate:
`BUILD_PORTFOLIO_REOPTIMIZATION_MODEL_BASIS_V2`
<!-- SIGNALFORGE_ZERO_INCUMBENT_ACTION_CLOSURE_END -->

<!-- SIGNALFORGE_ALPACA_CONTRACT_IDENTITY_MULTIPLIER_BEGIN -->
## Alpaca Contract Identity + Multiplier Authority

Updated UTC: `2026-09-02T17:43:14.893886Z`

Internal retained contracts:
`3608`

Unique current-chain identity matches:
`3608`

Direct OCC identities from chain:
`0`

OCC identities reconstructed from exact chain semantics:
`3608`

Unresolved broker identities:
`0`

Alpaca-validated option contracts:
`3608`

Physical Alpaca `size` multipliers:
`3608`

Observed multiplier values:
`[100.0]`

Dollar risk-capital complete:
`2578 / 2578` candidates  
`3947 / 3947` candidate-horizon units

Silent multiplier `100` default:
**NOT USED**

Next gate:
`BUILD_PORTFOLIO_REOPTIMIZATION_ENGINE`
<!-- SIGNALFORGE_ALPACA_CONTRACT_IDENTITY_MULTIPLIER_END -->

<!-- SIGNALFORGE_HISTORICAL_REPLAY_PORTFOLIO_ACCOUNT_STATE_BASIS_V2_BEGIN -->
<!-- SIGNALFORGE_HISTORICAL_REPLAY_ACCOUNT_CAPITAL_INITIALIZATION_CONTRACT_BEGIN -->
<!-- SIGNALFORGE_HISTORICAL_REPLAY_ACCOUNT_CAPITAL_AUTHORITY_SELECTION_BEGIN -->
## Historical Replay Account-Capital Authority Selection - Accepted

Updated UTC: `2026-09-02T23:59:00Z`

- Decision: `HISTORICAL_REPLAY_ACCOUNT_CAPITAL_INITIALIZATION_AUTHORITY_SELECTED_PROSPECTIVELY_ACCEPTED`
- Pre-existing starting-capital authority found: `false`
- Selected initial replay equity / cash / simulated buying power: `$100,000 / $100,000 / $100,000`
- Initial total exact-max-loss budget: `$10,000`
- Initial per-symbol exact-max-loss budget: `$2,000`
- Amount prospectively selected, not inferred or tuned: `true`
- Current Alpaca equity/buying power used: `false`
- Historical broker buying-power claim: `false`
- Synthetic leverage: `false`; cash equals equity; simulated buying power equals cash
- Total risk formula: `MIN(10% of replay account equity, simulated replay capital ceiling)`
- Per-symbol risk formula: `MIN(total SignalForge risk budget, 2% of replay account equity)`
- Base quantity cap / zero-risk quantity cap: `1 / 1`
- Exact max-loss authority: `MATHEMATICAL_EXACT_MAX_LOSS_DOLLARS`
- HE/SFE filtering: `not used`
- Carry-forward: equity, cash, positions, realized PnL, unrealized MTM, allocations, and transitions derive from prior replay state; no daily reset
- Contract: `artifacts/current_run/15_select_historical_replay_account_capital_authority_v1445mftfiddaeccbambbt/historical_replay_account_capital_authority_v100.json`
- Contract SHA-256: `6e39b5af472ed319ad53eea7ed666fb9b3bc8c5fa6ef62f321efbd4dbb7e6b2f`
- Portfolio Re-Optimization executed: `false`
- Order Handoff executed: `false`
- Blocker count: `0`
- Next gate: `RUN_SINGLE_DATE_HISTORICAL_PORTFOLIO_REOPTIMIZATION_CANARY`

This closes, documents, and accepts only the prospective capital authority.
The nominal values were selected before observing any historical portfolio
result and are not current Alpaca or historical broker claims.
<!-- SIGNALFORGE_HISTORICAL_REPLAY_ACCOUNT_CAPITAL_AUTHORITY_SELECTION_END -->

## Historical Replay Account-Capital Initialization Contract - Accepted Unresolved

Updated UTC: `2026-09-02T23:59:00Z`

- Decision: `HISTORICAL_REPLAY_ACCOUNT_CAPITAL_INITIALIZATION_CONTRACT_DOCUMENTED_COMPLETE_ACCEPTED_UNRESOLVED_NUMERIC_AUTHORITY`
- Pre-existing starting-capital authority found: `false`
- Numeric initial equity selected: `false`
- Amount inferred or tuned: `false`
- Contract: `artifacts/current_run/15_historical_replay_account_capital_initialization_contract_v1445mftfiddaeccbambs/historical_replay_account_capital_initialization_contract_v100.json`
- Contract SHA-256: `8840df2e1bfdd5c5b805cf535f4ce1c42e9d3050091cd371f0b14a6b0057d26a`
- Unresolved parameters: `initial_replay_equity_dollars`, `initial_replay_cash_dollars`, `initial_replay_buying_power_dollars`
- Capital ceiling: simulated replay policy, not historical Alpaca buying power
- Total risk budget: `MIN(10% of replay account equity, simulated replay capital ceiling)`
- Per-symbol risk budget: `MIN(total SignalForge risk budget, 2% of replay account equity)`
- Base quantity cap / zero-risk quantity cap: `1 / 1`
- Exact max-loss authority: `MATHEMATICAL_EXACT_MAX_LOSS_DOLLARS`
- Carry-forward: accepted account state, allocations, transitions, PnL, cash, equity, and positions; no daily reset or repeated zero-incumbent reset
- Portfolio Re-optimization and Order Handoff: `not executed`
- Blocker count: `0`
- Next gate: `SELECT_HISTORICAL_REPLAY_ACCOUNT_CAPITAL_INITIALIZATION_AUTHORITY`

This closes, documents, and accepts the contract only. `REPLAY_SEED_INITIALIZATION`
establishes initial incumbent-position state and does not imply capital.
<!-- SIGNALFORGE_HISTORICAL_REPLAY_ACCOUNT_CAPITAL_INITIALIZATION_CONTRACT_END -->

## Historical Replay Portfolio/Account-State Basis V2 - Accepted

Updated UTC: `2026-09-02T23:59:00Z`

- Decision: `HISTORICAL_REPLAY_PORTFOLIO_ACCOUNT_STATE_BASIS_DOCUMENTED_COMPLETE_ACCEPTED`
- Existing production optimizer reused: `true`
- Historical replay capital policy already existed: `false`
- Capital amount invented: `false`
- Basis artifact: `artifacts/current_run/15_portfolio_reoptimization_model_basis_v2_v1445mftfiddaeccbambsv/historical_replay_portfolio_account_state_basis_v2.json`
- Basis SHA-256: `13e830922cc032d50a27d0089994fcba2cde3e0489d49a6d539249af1752f0a5`
- Accepted policy semantics: one selected structure per symbol; exact mathematical max-loss capital; no fill-probability capital relief; no HE/SFE filters; quantity per selected structure `1`; zero-risk quantity cap `1`
- Carry-forward: later replay dates inherit prior account state, allocations, transitions, realized/unrealized PnL, and incumbent positions; no repeated zero reset
- `REPLAY_SEED_INITIALIZATION` is distinct from `HISTORICAL_REPLAY_ACCOUNT_CAPITAL_INITIALIZATION`; zero incumbents imply no capital amount.
- Portfolio Re-Optimization executed: `false`
- Order Handoff executed: `false`
- Blocker count: `0`
- Next gate: `DEFINE_HISTORICAL_REPLAY_ACCOUNT_CAPITAL_INITIALIZATION_CONTRACT`

This closes, documents, and accepts the historical replay portfolio/account-
state basis only. No historical equity, cash, buying power, or capital amount
was invented or bound.
<!-- SIGNALFORGE_HISTORICAL_REPLAY_PORTFOLIO_ACCOUNT_STATE_BASIS_V2_END -->

<!-- SIGNALFORGE_PORTFOLIO_REOPT_ENGINE_BEGIN -->
## Portfolio Re-Optimization Engine

Updated UTC: `2026-09-02T19:40:32.758774Z`

Phase 13 status:
**ENGINE_BUILT_WAITING_ON_RISK_AND_CONCENTRATION_POLICY**

Production engine:
`C:\Users\02011715\Documents\SignalForgeRuntime\src\signalforge\engines\portfolio_construction\portfolio_reoptimization_v100.py`

Solver:
`SCIPY_OPTIMIZE_MILP_HIGHS`

Current optimization universe:
- incumbent action candidates: `0`
- candidate-horizon units: `3947`
- unique candidates: `2578`
- symbol groups: `193`

Objective:
`MAXIMIZE TOTAL EXECUTION-ADJUSTED EXPECTED ATTEMPT PNL DOLLARS`

Hard architecture:
- one selected structure/horizon per symbol
- integer structure quantity
- total exact max-loss capital within explicit SignalForge risk budget
- CASH/no-trade is always available
- no Historical Expectancy sign filter
- no negative-EV hard pre-filter
- no fill-probability capital relief

Alpaca `options_buying_power` is bound as the broker hard-capacity ceiling.
It is **not automatically the SignalForge target risk budget**.

Portfolio optimization has not run because the risk-budget and concentration
policy has not yet been explicitly bound.

Next gate:
`BIND_PORTFOLIO_RISK_BUDGET_AND_CONCENTRATION_POLICY`
<!-- SIGNALFORGE_PORTFOLIO_REOPT_ENGINE_END -->

<!-- SIGNALFORGE_PORTFOLIO_RISK_POLICY_BEGIN -->
## Portfolio Risk Budget + Concentration Policy

Updated UTC: `2026-09-02T20:01:13.613773Z`

Status: **BOUND_ACCEPTED**

Policy: `signalforge_paper_portfolio_risk_policy_v100`

Total simultaneous exact max-loss budget:
`MIN(10% OF ACCOUNT EQUITY, ALPACA OPTIONS_BUYING_POWER)`

Per-symbol exact max-loss cap:
`MIN(TOTAL RISK BUDGET, 2% OF ACCOUNT EQUITY)`

Maximum positions: `UNSET`

Zero-risk quantity cap: `1`

Current candidate metrics used to tune policy: **FALSE**

Portfolio Re-Optimization: **READY_TO_EXECUTE_CURRENT_ALLOCATION**

Next gate: `RUN_CURRENT_PORTFOLIO_REOPTIMIZATION_AND_FREEZE_ALLOCATION`
<!-- SIGNALFORGE_PORTFOLIO_RISK_POLICY_END -->

<!-- SIGNALFORGE_CURRENT_PORTFOLIO_REOPT_BEGIN -->
## Current Portfolio Re-Optimization

Updated UTC: `2026-09-02T20:09:29.331749Z`

Status:
**SOLVED_WAITING_ON_QUANTITY_EXECUTION_SCALING**

Solver:
`SCIPY_OPTIMIZE_MILP_HIGHS`

Current universe:
- candidate-horizon units: `3947`
- symbol groups: `193`
- incumbent action candidates: `0`

Selected structures:
`10`

Selected total quantity:
`3013`

Selected structures with quantity > 1:
`5`

Maximum selected quantity:
`1000`

Total exact max loss:
`9996.0`

Risk-budget utilization:
`0.9996`

Total execution-adjusted expected attempt PnL:
`34681956.75063297`

Deterministic replay:
`True`

Allocation freeze authorized:
`False`

Quantity-scaling rule:
Execution-adjusted candidate value is authoritative at the base candidate
quantity. A selected quantity above one requires explicit quantity-aware
execution/fill/slippage/capacity authority before the allocation can be frozen.

Next gate:
`BIND_QUANTITY_AWARE_EXECUTION_SCALING_OR_CAP`
<!-- SIGNALFORGE_CURRENT_PORTFOLIO_REOPT_END -->

<!-- SIGNALFORGE_BASE_QUANTITY_EXECUTION_CAP_BEGIN -->
## Base-Quantity Execution Consistency Cap

Updated UTC: `2026-09-02T20:38:19.788558Z`

Status: **BOUND_ACCEPTED**

Maximum quantity per selected structure:
`1`

Reason:
Current execution/fill/slippage/capacity and execution-adjusted expected
attempt PnL are authoritative for the base candidate structure quantity only.

The prior unconstrained quantity solve selected:
- structures: `10`
- total quantity: `3013`
- structures with quantity > 1: `5`
- maximum selected quantity: `1000`

That solution is diagnostic only and remains **NOT FROZEN**.

This cap does not change:
- total risk budget
- per-symbol concentration policy
- candidate eligibility
- Historical Expectancy authority
- Forecast valuation
- Execution/Fill model at base quantity

Current candidate metrics used to tune cap:
**FALSE**

Quantity-aware execution scaling may be introduced later only after explicit
authority/calibration.

Next gate:
`RERUN_CURRENT_PORTFOLIO_REOPTIMIZATION_WITH_BASE_QUANTITY_CAP_AND_FREEZE`
<!-- SIGNALFORGE_BASE_QUANTITY_EXECUTION_CAP_END -->

<!-- SIGNALFORGE_PORTFOLIO_REOPT_CLOSURE_BEGIN -->
## Phase 13 - Portfolio Re-Optimization Closure

Updated UTC: `2026-09-02T20:42:09.278826Z`

Status:
**COMPLETE_ACCEPTED**

Allocation ID:
`portfolio_72db6ec9b0cba63b597bf063`

Canonical allocation:
`C:\Users\02011715\Documents\SignalForgeRuntime\runtime\current_allocation\signalforge_current_portfolio_allocation_v100.json`

Canonical allocation SHA-256:
`d62dc648ea4367d6775b989f0dcc89467d40b073936677c1520d9d6ecf7d584c`

Current universe:
- candidate-horizon units: `3947`
- symbol groups: `193`
- incumbent action candidates: `0`

Selected:
- structures: `100`
- symbols: `100`
- total structure quantity: `100`
- quantity > 1 selections: `0`

Portfolio:
- total exact max loss: `9998.0`
- risk-budget utilization: `0.9998`
- total execution-adjusted expected attempt PnL: `2619228.8958045784`

Accepted invariants:
- deterministic replay: `TRUE`
- one structure per symbol: `TRUE`
- base modeled quantity only: `TRUE`
- total exact max loss within policy: `TRUE`
- per-symbol exact max loss within policy: `TRUE`
- zero-risk quantity cap respected: `TRUE`
- Historical Expectancy live filter: `FALSE`
- negative expected-value hard filter: `FALSE`
- fill probability used as capital relief: `FALSE`

Paper order emission:
`FALSE`

Phase 14:
**NEXT**

Next gate:
`BUILD_ENTRY_TRANSITION_EXIT_ORDER_CONTRACT`
<!-- SIGNALFORGE_PORTFOLIO_REOPT_CLOSURE_END -->

<!-- SIGNALFORGE_PHASE14_ORDER_CONTRACT_BEGIN -->
## Phase 14 - Entry / Transition / Exit Order Contract

Updated UTC: `2026-09-02T20:46:47.944061Z`

Status:
**COMPLETE_ACCEPTED**

Current frozen allocation:
`portfolio_72db6ec9b0cba63b597bf063`

Current actions:
- ENTRY: `100`
- HOLD: `0`
- transition/exit: `0`
- incumbent positions: `0`

Current order intents:
- single-leg: `4`
- multi-leg: `96`
- maximum leg count: `4`

Alpaca Paper mapping:
- one-leg option entry: `simple`
- multi-leg option entry: `mleg`
- strategy quantity: `1`
- MLeg limit-price sign: `positive debit / negative credit`
- per-leg position intent: `buy_to_open / sell_to_open`

Frozen reference marketable prices:
**EVIDENCE ONLY - NOT SUBMIT AUTHORITY**

Every order requires at emission time:
- fresh execution quote
- fresh limit price
- fresh account/position validation
- allocation provenance validation
- PAPER environment guard

Submit-ready frozen orders:
`0`

Paper orders emitted:
`0`

Live orders emitted:
`0`

Next gate:
`BUILD_INTEGRATED_HISTORICAL_WALK_FORWARD_REPLAY`
<!-- SIGNALFORGE_PHASE14_ORDER_CONTRACT_END -->

<!-- SIGNALFORGE_20260710_HISTORICAL_EXPECTANCY_BINDING_BEGIN -->
## 2026-07-10 Historical Expectancy Supporting-Evidence Binding

Updated UTC: `2026-09-02`

Status:
**COMPLETE_ACCEPTED**

Decision:
`SINGLE_DATE_HISTORICAL_EXPECTANCY_SUPPORTING_EVIDENCE_BINDING_ACCEPTED`

Accepted input population:
- Pareto input rows: `314,880`
- cohorts: `615`
- retained rows: `2,983`
- dominated rows: `311,897`
- accepted Pareto SHA-256: `e99d7a68127f84afcb056c798ee457c6839eec7bd74e9e398c22d61c08f5df9b`

Historical evidence chronology:
- canonical COMPLETE outcomes inspected: `11,743`
- canonical INCOMPLETE outcomes inspected: `1,669`
- COMPLETE outcomes observable by `2026-07-10`: `11,743`
- future-known COMPLETE outcomes excluded: `0`
- latest eligible outcome availability date: `2026-05-08`
- chronology violations: `0`
- future-known contamination: `0`

Annotation closure:
- annotations: `2,983 / 2,983`
- retained rows with operator history: `1,386`
- retained rows with explicit no-prior-operator-history: `1,597`
- operators with history: `12`
- operators without history: `4`
- duplicate annotation keys: `0`
- retained key changes: `0`
- deterministic replay: `TRUE`
- accepted prospective estimator parity: `TRUE`

Authority boundaries:
- Historical Expectancy supporting evidence only: `TRUE`
- candidate filtering: `FALSE`
- candidate ranking: `FALSE`
- expectancy-sign filtering: `FALSE`
- SFE filtering: `FALSE`
- Pareto override: `FALSE`
- historical holding-period to Forecast-horizon mapping: `FALSE`
- Execution / Fill executed: `FALSE`

Output:
`C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\17_single_date_historical_expectancy_v1445mftfiddaeccbambqy\historical_expectancy_annotations_2026_07_10_v1445mftfiddaeccbambqy.jsonl`

Output SHA-256:
`18f3b376ad548996379b36623036a33c7a795e0d8eb1942d1a9b1ece815ada7d`

Evidence:
`C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\17_single_date_historical_expectancy_v1445mftfiddaeccbambqy\result_v1445mftfiddaeccbambqy.json`

Next gate:
`RUN_SINGLE_DATE_HISTORICAL_EXECUTION_FILL_CANARY`
<!-- SIGNALFORGE_20260710_HISTORICAL_EXPECTANCY_BINDING_END -->

<!-- SIGNALFORGE_20260710_HISTORICAL_MULTIPLIER_AUTHORITY_BINDING_BEGIN -->
## 2026-07-10 Historical Physical Contract Multiplier Authority Binding

Updated UTC: `2026-09-02`

Status:
**BLOCKED_EXTERNAL_AUTHORITY_REQUIRED**

Decision:
`HISTORICAL_PHYSICAL_CONTRACT_MULTIPLIER_AUTHORITY_ACQUISITION_BLOCKED`

This is a bounded handoff seam for the exact `1,757` option series required by
the accepted July-10 Execution/Fill population. The accepted historical chain
rebind remains authoritative and is registered independently:

- chain rows: `157,920`
- chain SHA-256: `f577e4ea253eb4a487b97831f09c9315a088eb77985fd663c47041c5d85d9af5`
- identity rows: `1,757 / 1,757` unique
- underlying/search symbols: `123`

Local raw and normalized ThetaData sources were inspected. Neither carries a
physical multiplier, deliverable, or adjustment authority. No independent OCC
or historical contract-master artifact is present locally. The bounded OCC
probe returned HTTP `403`; no external values were fabricated and no default
`100` was applied.

Historical interface repair:
- `single_date_valuation_adapter_v100.py` now requires an explicit physical
  multiplier authority and fails closed when absent.
- production valuation mathematics are unchanged.
- the prior July-10 valuation output is preserved as evidence only and is not
  governance-final until authority-backed parity revalidation.

Default classification:
- exercised historical path (repaired): prior literal `multiplier=100.0` in
  the historical valuation adapter;
- latent/unexercised: `existing_position_action_generator_v100.py` callable
  default `multiplier: float = 100.0`;
- prospective/current-date only: Alpaca contract multiplier authority
  adapters; these are not historical authority.

Capital reconciliation:
the prospectively selected `$100,000` replay authority remains unchanged. The
older unresolved initialization contract is recorded as stale/superseded and
does not override the selected authority.

Acquisition contract:
`artifacts/current_run/17_bind_historical_physical_contract_multiplier_authority_v1445mftfiddaeccbambra/external_multiplier_acquisition_contract_v1445mftfiddaeccbambra.json`

Acquisition contract SHA-256:
`af22192a03a6e9f76269c0a2af02197a04de38aceb799e96b77562cd46ad614f`

Binding result SHA-256:
`1634fb6d1bb9a6832fdefcbd1b5868e16c629b16f27f71bab203dfac806b6d04`

Historical multiplier binding module SHA-256:
`52ac2e63af89f18fa74f3cc3d1f9495683a1612ee8373e5e9b60e3a0d20ced1d`

Source inventory:
`artifacts/current_run/17_bind_historical_physical_contract_multiplier_authority_v1445mftfiddaeccbambra/historical_multiplier_source_inventory_v1445mftfiddaeccbambra.json`

Construction SHA reconciliation remains a separate unresolved provenance
blocker; no Construction module was modified.

Portfolio Re-optimization: **NOT EXECUTED**

Order Handoff: **NOT EXECUTED**

Next gate:
`ACQUIRE_OCC_MULTIPLIER_AUTHORITY_BY_UNDERLYING_AND_SERIES_IDENTITY`
<!-- SIGNALFORGE_20260710_HISTORICAL_MULTIPLIER_AUTHORITY_BINDING_END -->

<!-- SIGNALFORGE_20260710_OCC_MULTIPLIER_BROWSER_ACQUISITION_BEGIN -->
## 2026-07-10 OCC Multiplier Authority Acquisition

Updated UTC: `2026-09-02`

Status:
**BLOCKED_MANUAL_BROWSER_EXPORT_REQUIRED**

Decision:
`OCC_MULTIPLIER_AUTHORITY_MANUAL_BROWSER_EXPORT_REQUIRED`

The OCC Information Memo browser page is reachable and exposes keyword, title,
memo-number, posted-date, effective-date, Contract Adjustment, Options, and
CSV-export controls. The Codex browser interface cannot submit the form or
download the export, so no memo or multiplier was accepted.

Frozen bounded manifest:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/occ_123_symbol_acquisition_manifest_v1445mftfidbambs2.json`

Manifest SHA-256:
`294d3fe9ec6fa3f6b8ea07c82836575225d5a8ac7b0ea2df7d1620ed5ed0440b`

Coverage:
- symbols: `123`
- required series: `1,757`
- resolved: `0`
- unresolved: `1,757`
- OCC memos used: `0`
- future-effective memos excluded: `0`
- default multiplier: **not applied**
- current Alpaca: **not used**

Manual browser steps and strict import validation:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/manual_occ_acquisition_steps_v1445mftfidbambs2.md`

Valuation replay, Pareto, Historical Expectancy, Execution/Fill, Portfolio
Re-optimization, and Order Handoff were not executed.

Next gate:
`ACQUIRE_OCC_MULTIPLIER_AUTHORITY_BY_UNDERLYING_AND_SERIES_IDENTITY`
<!-- SIGNALFORGE_20260710_OCC_MULTIPLIER_BROWSER_ACQUISITION_END -->

<!-- SIGNALFORGE_20260710_OCC_MULTIPLIER_BROWSER_BATCH_ACQUISITION_BEGIN -->
## 2026-07-10 OCC Multiplier Authority Batched Manual Acquisition

Updated UTC: `2026-09-02`

Status:
**BLOCKED_MANUAL_BROWSER_EXPORT_REQUIRED**

Decision:
`OCC_MULTIPLIER_AUTHORITY_BATCHED_MANUAL_EXPORT_REQUIRED`

The frozen 123-symbol / 1,757-series manifest is deterministically partitioned
into 13 browser-safe batches of 10 symbols each, with a final batch of 3.
Each batch contains a quoted `OR` keyword query, OCC browser URL, bounded
Contract Adjustment + Options category filters, Posted Date end
`2026-07-10`, Effective Date end `2026-07-10`, and an expected CSV filename.

Batch manifest:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/occ_13_batch_acquisition_manifest_v1445mftfidbambs3.json`

Batch manifest SHA-256:
`100d7c4e551e84fea5497cabb40b7fe46070a8d3013430aed5274638695a844f`

Batch contract:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/batch_contract_v1445mftfidbambs3.json`

Batch contract SHA-256:
`c73a0a6d08131276925ff4dab3f1d9195800d37e708c424d84db44f486ed1db4`

Batch result:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/batch_result_v1445mftfidbambs3.json`

Batch result SHA-256:
`826802b3cf19569754820d80709649a9bf37f0baf16d43b00e7b04f3578eee45`

Manual CSV import directory:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/manual_occ_csv_exports`

Strict importer:
`tools/workflow/historical_replay/acquire_occ_multiplier_authority_v100.py`

Strict importer SHA-256:
`a695bed6bf1f411aab78381670ecfaa8c106f3edbdc82452aaa729e3120d9f23`

Print-only PowerShell helper:
`tools/workflow/historical_replay/open_occ_multiplier_batches.ps1`

PowerShell helper SHA-256:
`49ca74b3333d41433191e48f2aa86f3be4f188e17ed8fd3deb7a8ec6ae57d396`

The strict importer now consumes all CSVs in that directory, deduplicates
memo rows, rejects future-posted/future-effective and Alpaca sources, checks
exact series identity, distinguishes premium/strike multiplier from
deliverable semantics, and leaves ambiguous adjusted series unresolved.
No multiplier values have been assigned; default `100` remains forbidden.

No browser searches were executed by Codex. Valuation, Pareto, Historical
Expectancy, Execution/Fill, Portfolio Re-optimization, and Order Handoff were
not executed. The Construction SHA reconciliation remains a separate seam.

Next gate:
`ACQUIRE_OCC_MULTIPLIER_AUTHORITY_BY_UNDERLYING_AND_SERIES_IDENTITY`
<!-- SIGNALFORGE_20260710_OCC_MULTIPLIER_BROWSER_BATCH_ACQUISITION_END -->

<!-- SIGNALFORGE_20260710_OCC_MULTIPLIER_MANUAL_IMPORT_BEGIN -->
## 2026-07-10 OCC Multiplier Authority Manual Import

Updated UTC: `2026-09-03`

The 13 corrected CSV exports were imported as memo-level evidence. They
contain 194 rows read, 186 unique in-boundary memo rows, and 2 duplicate rows
across batches. Six future-posted rows (four also future-effective) were
excluded by the July-10 boundary. The memo exports contain no contract-specific
multiplier or deliverable fields.

Per-series authority:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/occ_manual_authority.jsonl`

Authority SHA-256:
`706b98d79bf3434b5f6c69b195e36e571254d02256ba55d88719241f0c4dbd27`

All 1,757 required identities are represented exactly once. 105 series carry
symbol-matched adjustment-memo evidence but remain ambiguous; the other 1,652
series remain unresolved because no frozen standard-contract authority or
contract-specific deliverable was present. No multiplier or deliverable value
was assigned.

Memo export provenance:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/occ_memo_export_provenance_v1445mftfidbambs4.json`

Memo provenance SHA-256:
`a369a05315a98f35e123e7e68ca5f02ebe0feab47e20f7fa6e0cc023f2a8cc4b`

Strict importer result:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/occ_manual_authority_import_result.json`

Strict importer result SHA-256:
`325f79f8aa427d6498f1ddee63b6ecbf7429789e6bd8c047fc0ffcabf7d3c419`

Result: **INCOMPLETE**, resolved `0`, unresolved `1,757`, standard-100
resolved `0`, adjusted/nonstandard resolved `0`, duplicate contract keys `0`,
future-posted exclusions `6`, future-effective exclusions `4`, current Alpaca `false`, default
multiplier `false`. Valuation and all downstream gates were not executed.

Next gate:
`ACQUIRE_OCC_MULTIPLIER_AUTHORITY_BY_UNDERLYING_AND_SERIES_IDENTITY`
<!-- SIGNALFORGE_20260710_OCC_MULTIPLIER_MANUAL_IMPORT_END -->

<!-- SIGNALFORGE_20260710_OCC_MULTIPLIER_DETAIL_ACQUISITION_CONTRACT_BEGIN -->
## 2026-07-10 OCC Standard Specification and Memo-Detail Acquisition Contract

Updated UTC: `2026-09-03`

The accepted memo-search exports were reduced without repeating the 13 OCC
searches.  The on-disk evidence contains 194 rows read, 186 unique
in-boundary memo rows, and 2 duplicate rows.  Of those valid rows, 82 distinct
memo numbers are relevant to the 105 ambiguous required series; 104 valid rows
are irrelevant to the required series.  The prompt's earlier count of 108
unique in-boundary rows is not supported by the current files and is not used.

Candidate standard-contract series: `1,652`.  Ambiguous memo-matched series:
`105`.  The memo-number-to-contract mapping is frozen in:

`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/occ_standard_and_memo_detail_acquisition_manifest_v1445mftfidbambs5.json`

Manifest SHA-256:
`bac5e40f44c9a575e09429bc18383f219d2ae90c8a6f25ba0663b19d137435d9`

The normative standard-contract import contract is:

`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/occ_standard_spec_import_contract_v1445mftfidbambs5.json`

Standard import contract SHA-256:
`856cc83c0ead11a18543cc4aaba58fc513f5b4d3a0a583fa8f80cc6d6aa4651d`

Manual detail directory:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/manual_occ_detail_exports`

Print-only browser helper:
`tools/workflow/historical_replay/open_occ_multiplier_detail_acquisition.ps1`

Helper SHA-256:
`32039b1bd32ff4593b9baa55f7ff27f30d5a8b4a6e0e8909cbbc28c702fdd782`

The strict importer remains fail-closed.  It can consume physically saved OCC
standard specification pages and exact-series memo-detail records, but it does
not infer product class, adjusted status, multiplier, or deliverable from a
ticker, OSI syntax, memo absence, or a literal `100`.  No browser search was
executed by Codex.  Downstream Valuation, Pareto, Historical Expectancy,
Execution/Fill, Portfolio Re-optimization, and Order Handoff were not executed.

The current gate remains blocked pending manual OCC detail acquisition.

Next gate:
`ACQUIRE_OCC_MULTIPLIER_AUTHORITY_BY_UNDERLYING_AND_SERIES_IDENTITY`
<!-- SIGNALFORGE_20260710_OCC_MULTIPLIER_DETAIL_ACQUISITION_CONTRACT_END -->

<!-- SIGNALFORGE_20260710_OCC_MEMO_LINKAGE_RECONCILIATION_BEGIN -->
## 2026-07-10 OCC Memo Linkage Reconciliation - Edge Interpretation Superseded

Updated UTC: `2026-09-03`

The 13 manual OCC CSV exports were re-evaluated locally without OCC network
access.  The prior 82-memo / 1,380-association set was generated by broad
title-symbol matching.  Exact title-field parsing now distinguishes explicit
option-symbol authority from title/entity and other non-authoritative matches.

Reconciliation artifact:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/occ_memo_linkage_reconciliation_v1445mftfidbambs6.json`

Artifact SHA-256:
`03953e7d5835df09cc60ecaf27e9538a9b3875ecc35bb18252ea9392f7469443`

- Required contracts: `1,757`
- Candidate standard contracts remain pending normative specification binding: `1,652`
- Prior ambiguous contracts: `105`
- Prior candidate memos / associations: `82 / 1,380`
- Rebuilt associations: `1,380`
- Strong exact-symbol associations: `211` across `88` contracts and `13` memos
- Non-authoritative residual associations: `1,169`
- Contracts with no strong linkage and still requiring memo detail: `17`
- Minimal distinct memo-detail set: `13`
- Current Alpaca authority: `false`; default multiplier: `false`

The Edge-derived PDF snapshot acceptance and all PDF text/wrapper interpretations
derived from it are preserved as diagnostic evidence but superseded as OCC
content authority.  The probe exposed a Cloudflare challenge target, with
7 extracted URLs, 0 memo-number URLs, 0 PDF candidates, and 0 embedded document
targets.  No bypass or new OCC acquisition was performed.

The local CSV files report `186` unique in-boundary memo rows (194 raw, 2
duplicates, 6 future-posted and 4 future-effective exclusions); the previously
reported `108` count is not supported by the current files and is not used.
No downstream gate was executed.

Next gate:
`ACQUIRE_OCC_MULTIPLIER_AUTHORITY_BY_UNDERLYING_AND_SERIES_IDENTITY`
<!-- SIGNALFORGE_20260710_OCC_MEMO_LINKAGE_RECONCILIATION_END -->

<!-- SIGNALFORGE_20260710_OCC_FINAL_MANUAL_EVIDENCE_HELPER_BEGIN -->
## 2026-07-10 OCC Final Manual Evidence Helper

Updated UTC: `2026-09-03`

The final manual evidence requirement is frozen at 15 pages: 2 official OCC
normative product specifications and 13 exact-linked memo details.  The helper
is print-only by default and optionally opens one page at a time in the normal
browser.  It copies the expected filename, waits for confirmation, verifies the
file exists, and records SHA-256; it never scrapes or automates page interaction.

Requirement:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/occ_final_manual_detail_requirement_v100.json`

Evidence directory:
`artifacts/current_run/17_acquire_occ_multiplier_authority_v1445mftfidbambs2/manual_occ_final_evidence_v100`

Helper:
`tools/workflow/historical_replay/open_occ_final_manual_evidence_helper.ps1`

Helper SHA-256:
`a14f00eed1ea869e1e344260ddf1748b688bc6293e4aa5c48434ec7ae5b354c2`

No pages were opened by Codex.  No strict importer or downstream gate was run.

Next gate:
`ACQUIRE_OCC_MULTIPLIER_AUTHORITY_BY_UNDERLYING_AND_SERIES_IDENTITY`
<!-- SIGNALFORGE_20260710_OCC_FINAL_MANUAL_EVIDENCE_HELPER_END -->
