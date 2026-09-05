SignalForge 01D tracker acceptance v1.0.55

Purpose
-------
Accept the completed 01D Unified State Feature History into the three current
workflow tracker surfaces after re-validating the physical 01D artifact.

Physical gate
-------------
UNIFIED_STATE_FEATURE_HISTORY_READY
250,239 output rows
193 symbols
1,317 dates
2021-06-01 .. 2026-08-27
0 missing regime pairs
0 missing asset pairs
3,942 missing option pairs
0 duplicate symbol/date keys
GLDM absent
rows SHA256 matches refresh_summary.json

Tracker transition
------------------
01D Unified State Feature History -> ACCEPTED
02 Forecast frozen v1.4.8 -> NEXT
accepted_through -> 01D_unified_state_feature_history
next_gate -> RUN_02_FORECAST_FROZEN_V1_4_8

Run
---
powershell -ExecutionPolicy Bypass -File .\tools\workflow\state\run_accept_01D_tracker_v1055.ps1
