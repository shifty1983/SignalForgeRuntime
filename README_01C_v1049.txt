SignalForge 01C Streaming Historical Option State v1.0.49

Purpose
-------
Build 01C Historical Option State fresh from the repaired normalized ThetaData
authority v1576. No prior Construction/R5/Expectancy datasets are used.

Semantics
---------
- at_time_quote is the authoritative logical contract population.
- Exact enrichment key:
  (symbol, observation_date, expiration, strike, right)
- Greeks enrich implied_volatility and volume.
- Open Interest enriches open_interest.
- Greek quote values never substitute for at_time_quote.
- spread_pct = (ask - bid) / ((bid + ask) / 2) when mid > 0.
- Existing option_behavior_state.py historical_replay semantics are invoked
  independently for each symbol/date.
- Greek-only and OI-only rows are tracked and excluded from population.
- No cross-date state is introduced.

Performance
-----------
- Natural job unit: normalized symbol-quarter shard.
- Heavy quote-row shards are scheduled first.
- Dynamic ProcessPoolExecutor queue.
- Full run defaults to 10 local compute workers.
- Each worker streams .ndjson.zst input and holds at most one date group.
- Durable per-shard outputs and SQLite completion state support current-source
  fingerprinted resume.
- 70 GiB hard free-space floor.
- 30 GiB minimum free-RAM guard when psutil is available.

Safety
------
- No source authority mutation.
- No workflow tracker mutation.
- Tracker should advance from 01C to 01D only after the full physical gate is
  reviewed as ready.

Run canary first
----------------
powershell -ExecutionPolicy Bypass -File .\tools\workflow\state\run_01C_canary_v1049.ps1

Then, after canary review
-------------------------
powershell -ExecutionPolicy Bypass -File .\tools\workflow\state\run_01C_full_v1049.ps1
