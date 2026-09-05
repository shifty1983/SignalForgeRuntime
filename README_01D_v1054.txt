SignalForge 01D current alignment runtime v1.0.54

Architecture decision
---------------------
The existing alignment implementation is contained in
historical_regime_asset_options_alignment_cli.py.  It loads complete Asset and
Option JSONL indexes and also retains alignment rows for summary generation.

Unlike 01C, 01D is only a ~250k-row deterministic state join, so a 10-process
or quarter-sharded rewrite would add complexity without useful throughput.

v1.0.54 improves the architecture where it matters:
- resolves only current-run accepted 01B2/01B3/01C inputs;
- refuses stale default artifact paths;
- disables the old QC 5Y symbol-policy default;
- explicitly derives the 193-symbol universe from accepted current 01C;
- preserves the native alignment engine's row semantics;
- preserves regime_map_dates semantics;
- fingerprints all three accepted inputs plus the exact engine source;
- validates physical row/symbol/date/duplicate contracts before execution;
- writes into a staging directory;
- promotes the whole 01D artifact atomically only after physical acceptance;
- reuses an already-completed 01D result only when the complete source
  fingerprint and output SHA still match;
- does not mutate the workflow tracker.

Expected current contract
-------------------------
Asset rows: 254,181
Option rows: 250,239
Output rows: 250,239
Symbols: 193
Dates: 1,317
Date range: 2021-06-01 .. 2026-08-27
Missing regime pairs: 0
Missing asset pairs: 0
Missing option pairs: 3,942
Duplicate symbol/date: 0
GLDM absent

Run
---
powershell -ExecutionPolicy Bypass -File .\tools\workflow\state\run_01D_current_alignment_v1054.ps1
