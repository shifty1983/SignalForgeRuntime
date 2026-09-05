SignalForge Stage 02 Forecast current runtime v1.0.56

Purpose
-------
Rebuild Forecast v1.4.8 from the current repaired dataset without reusing old
Forecast history/data artifacts.

Architecture
------------
02A Current numeric Forecast daily state
  - current normalized ThetaData v1576 authority only
  - at_time_quote is the contract population
  - exact contract-key enrichment from greeks_eod and open_interest
  - current staged Market same-day close supplies underlying_price
  - native daily_option_state v1.4.3 aggregation semantics are reused unchanged
  - 4,246 symbol-quarter jobs
  - heavy-first dynamic ProcessPoolExecutor
  - 10 workers
  - atomic shard outputs
  - SQLite durable resume
  - promoted non-monotonic Q3 streams use the proven 01C bounded regrouping path
  - 70 GiB disk floor and 30 GiB free-RAM floor

02B Fresh Forecast target history
  - native history_from_daily_state v1.4.4 target semantics
  - horizons 5/10/20/40/60 calendar days
  - current staged FRED regime source
  - target_end chronology validated
  - stale recovered_320 provenance is replaced in the new history output
  - single-process: only ~250k daily rows, no useful parallel benefit

02C Frozen Forecast v1.4.8
  - frozen model map:
    artifacts/target_specific_forecast_refinement_v147_20260822T104703Z/
    target_specific_forecast_model_map_v147.json
  - CalibratedMultiTargetForecastingEngine semantics unchanged
  - decision date 2026-08-27
  - fresh 02B history only
  - current staged FRED regime
  - single-process: load the large chronology-safe history store once and score
    only 193 symbols x 5 horizons; process fan-out would duplicate the store on
    Windows and add overhead.

Current-data contract
---------------------
02A final daily-state rows expected: 250,239
symbols expected: 193
dates expected: 1,317
date range: 2021-06-01 .. 2026-08-27
duplicate symbol/date: 0
GLDM absent

No tracker mutation occurs.  Tracker acceptance is a separate gate after the
physical Stage 02 result passes.

Run sequence
------------
1. Canary:
   powershell -ExecutionPolicy Bypass -File .\tools\workflow\forecast\run_stage02A_canary_v1056.ps1

2. If canary is ready, full Stage 02:
   powershell -ExecutionPolicy Bypass -File .\tools\workflow\forecast\run_stage02_full_v1056.ps1
