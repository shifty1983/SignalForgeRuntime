SignalForge 01C tracker acceptance v1.0.53

Repair
------
v1.0.52 failed before tracker mutation because it looked for
selected_shard_count at the top level of refresh_summary.json.

The 01C runtime stores:
- inventory.selected_shard_count
- completed_shard_count at top level

v1.0.53 reads the runtime summary using that actual schema.  No 01C compute
is rerun and the failed v1.0.52 attempt made no tracker changes because the
physical acceptance gate failed before any write.

Tracker transition
------------------
01C Historical Option State -> ACCEPTED
01D Unified State Feature History -> NEXT
accepted_through -> 01C_historical_option_state
next_gate -> RUN_01D_UNIFIED_STATE_FEATURE_HISTORY

Run
---
powershell -ExecutionPolicy Bypass -File .\tools\workflow\state\run_accept_01C_tracker_v1053.ps1
