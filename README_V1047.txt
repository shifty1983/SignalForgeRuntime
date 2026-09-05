SignalForge 01B2 Accept + 01B3 Historical Asset Behavior v1.0.47

Does not rebuild the already-green 01B2 map.

Sequence:
1. Verify current physical 01B2 map:
   - is_ready true
   - 1,317 target/mapped dates
   - unmatched 0
   - weekly context failures 0
   - accepted overlay mismatches 0
   - chronology violations 0
2. Record 01B2 ACCEPTED and 01B3 NEXT.
3. Run the established native historical normalizer:
     python -m signalforge.backtesting.historical_behavior_row_normalizer_cli
   using:
     regime date map
     staged Market compatibility source
     2021-06-01 through 2026-08-27
     short window 20
     long window 50
     no option input (asset-only pass)
4. Route bundle into semantic State folders.
5. Validate physical 01B3:
   - normalizer ready, blockers 0
   - 254,179 asset rows
   - 193 symbols
   - 1,317 dates
   - two preserved historical deficit dates
   - no duplicate symbol/date keys
   - GLDM absent
   - 193 rows on Aug 25, 26, 27
   - option by-product empty
6. Only if accepted, advance 01C to NEXT.

No acquisition, source re-materialization, 01B2 recomputation, or canonical
mutation is performed.
