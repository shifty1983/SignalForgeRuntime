SignalForge Stage 04 normalized-authority binding repair v1.0.62b

The blocker inventory proved the issue conclusively.

For each symbol/stream, v1.0.62a found four physical q=3 files:
  normalized/
  malformed/
  excluded_expired/
  conflicts/

Only normalized/ is the accepted current option authority. The other three
trees are quarantine/audit products and must not be candidates for current
Stage 04 consumption.

v1.0.62b changes only the recursive discovery root from:
  <authority>.rglob("*.zst")

to:
  <authority>/normalized.rglob("*.zst")

The existing 2026Q3 and symbol/stream filters remain unchanged.

Expected binding:
  193 symbols x 3 streams = 579 normalized files
  ambiguous = 0
  missing = 0

No eligibility, strategy-map, rich-option, candidate, source-data, or tracker
semantics are changed.
