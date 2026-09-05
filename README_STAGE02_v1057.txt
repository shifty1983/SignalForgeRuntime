SignalForge Stage 02 zero-quote resume repair v1.0.57

Failure repaired
----------------
v1.0.56 reached 4,175 / 4,246 completed 02A shards and then failed on
DHS_2021Q2. The generated compatibility JSONL was empty, so detect_schema()
had no columns to infer.

This means the quote-anchored source population for that complete normalized
shard is zero. The correct Forecast daily-state output is therefore also zero
rows. No synthetic row should be created.

Repair
------
v1.0.57 bypasses detect_schema/run_duckdb only when quote_rows == 0 and emits
an empty atomic partition for that shard. All nonempty shards keep the exact
v1.0.56/native daily_option_state path.

Resume
------
The existing resume_v1056.sqlite and completed partition files are preserved.
Task/source fingerprints are unchanged. Completed shards with matching SHA are
reused; only unfinished or failed shards rerun.

Run
---
powershell -ExecutionPolicy Bypass -File .\tools\workflow\forecast\run_stage02_resume_v1057.ps1
