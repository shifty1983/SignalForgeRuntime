SignalForge Stage 04 stream binding repair v1.0.62

v1.0.61 searched for the literal token "2026Q3" in normalized paths.
The certified authority is physically partitioned as:

  normalized/<stream>/symbol=<SYMBOL>/year=2026/q=3.ndjson.zst

v1.0.62 binds those exact paths for at_time_quote, greeks_eod, and
open_interest. Expected current population is 193 symbols x 3 streams = 579.

No source data, map logic, eligibility logic, candidate policy, rich-option
semantics, or tracker state is changed.
