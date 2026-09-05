SignalForge Stage 03 Opportunity current runtime v1.0.59

Purpose
-------
Run the installed ForecastNativeOpportunityEngine v1.5.19 against only the
current accepted 01D State and 02 Forecast outputs.

Semantics preserved
-------------------
directionality = 2 * probability_up - 1
magnitude = expected_absolute_move
volatility_edge = -iv_realized_spread

The following remain intentionally unset:
score
convexity_preference
timing_urgency
tail_asymmetry

No strategy-family logic, expectancy filter, hard threshold, selection logic,
or ranking is introduced.

Architecture
------------
Single process. The workload is only 965 deterministic characterizations
(193 symbols x 5 horizons), so multiprocessing would add overhead.

Current bindings
----------------
State:
artifacts/current_run/01_state/unified_feature_history/
signalforge_historical_regime_asset_options_alignment_rows.jsonl

Forecast:
artifacts/current_run/02_forecast/02C_frozen_v148/
signalforge_calibrated_forecast_replay_v148.jsonl

Output:
artifacts/current_run/03_opportunity/
signalforge_forecast_native_opportunity_v1519.jsonl

Physical gates
--------------
965 output rows
193 symbols
5 horizons: 5,10,20,40,60
zero duplicate symbol/horizon keys
zero formula parity failures
zero invariant failures
score remains unset for every row
no tracker mutation

Run
---
powershell -ExecutionPolicy Bypass -File .\tools\workflow\opportunity\run_stage03_opportunity_v1059.ps1
