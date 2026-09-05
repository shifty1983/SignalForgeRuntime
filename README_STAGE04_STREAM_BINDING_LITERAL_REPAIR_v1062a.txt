SignalForge Stage 04 stream binding literal repair v1.0.62a

Why this repair exists
----------------------
The first v1.0.62 repair assumed a specific helper-function name in the
installed v1.0.61 source. The actual installed runner is compact and uses a
different source layout, so that structural patch could not find the block.

This repair is deliberately narrower: it patches only the bad physical-path
predicate itself.

Old predicate:
  normalized path contains "2026Q3"

New predicate:
  normalized path contains "year=2026" AND "q=3.ndjson.zst"

No eligibility, strategy-map, rich-option, candidate, source-data, or tracker
semantics are changed.

The repaired runner is written as v1.0.62a and executed immediately.
