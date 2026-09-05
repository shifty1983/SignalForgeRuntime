SignalForge 01C tracker acceptance v1.0.52

Purpose
-------
Accept the completed 01C Historical Option State into the three current
workflow tracker surfaces only after re-validating the physical 01C outputs.

Tracker surfaces
----------------
workflow/current/workflow_contract.json
workflow/current/workflow_ledger.md
artifacts/current_run/workflow_manifest.json

Physical acceptance gate
------------------------
HISTORICAL_OPTION_STATE_READY
4,246 completed shards
250,239 Option State rows
193 symbols
1,317 dates
2021-06-01 .. 2026-08-27
182,504,963 quote rows
85 quote rows without Greeks
2,342,984 quote rows without OI
915 Greek-only rows excluded
40,776 OI-only rows excluded
0 duplicate symbol/date keys
GLDM absent
output SHA256 values match refresh_summary.json

Tracker transition
------------------
01C Historical Option State -> ACCEPTED
01D Unified State Feature History -> NEXT
accepted_through -> 01C_historical_option_state
next_gate -> RUN_01D_UNIFIED_STATE_FEATURE_HISTORY

The updater is additive/minimal and does not rewrite the tracker from an old
template. It preserves existing contract/manifest content and installs a small
managed active-status block at the top of the ledger.

Run
---
powershell -ExecutionPolicy Bypass -File .\tools\workflow\state\run_accept_01C_tracker_v1052.ps1
