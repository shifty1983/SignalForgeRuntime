SignalForge 01A Accept + 01B1 Asset Behavior v1.0.46

Purpose
-------
Avoid mixed PowerShell/Python copy-paste parsing problems and run the next
State gate through one packaged workflow script.

Sequence
--------
1. Verify the already-built 01A FRED Weekly artifact:
   - is_ready = true
   - 1,317 unique dates
   - 2021-06-01 through 2026-08-27
   - no reported chronology/build failures
2. Record 01A as ACCEPTED in all three workflow tracking surfaces.
3. Run the existing native engine:
     signalforge.engines.behavior.market_price_behavior_cli
   with:
     short-window = 20
     long-window = 50
     annualization-factor = 252
4. Validate the native CLI summary:
   - is_ready = true
   - blocker_count = 0
   - observed symbols = 193
   - ready symbols = 193
   - skipped symbols = 0
   - GLDM absent
5. Only if 01B1 passes, update all three trackers:
   - workflow/current/workflow_contract.json
   - workflow/current/workflow_ledger.md
   - artifacts/current_run/workflow_manifest.json

On success:
  01A ACCEPTED
  01B1 ACCEPTED
  01B2 NEXT

No acquisition, source materialization, or canonical mutation is performed.


v1.0.46 repair
--------------
The v1.0.45 01A verifier omitted the native FRED Weekly date key.

Native weekly rows use:
  feature_date

The existing full-calendar regime-map builder reads:
  row.get("feature_date")

v1.0.46 validates 01A using feature_date first. No 01A computation is rerun.
