SignalForge Stage 04 execution-alias adapter repair v1.0.63

Purpose
-------
Repair only the current Stage 04 feature-row adapter after v1.0.62b proved
that all 193 current rich-option symbol shards are physically ready.

Diagnosis
---------
The current runner preserves rich option values under:
    feature_row.features.option.<field>
    feature_row.availability.option.<field>

The existing feature-native strategy-map core uses those nested domain maps for
economic criteria, but its execution evaluator consumes direct aliases for:
    expiration_count
    liquidity_state
    spread_state
    strike_count
    term_expiration_count

That mismatch caused all 1,930 strategy evaluations to report technical
missing-field blockers despite the rich-option shards containing the values.

Repair
------
- Preserve all existing asset/option/regime nested maps.
- Add the five direct execution aliases to features and availability.
- Do not modify strategy-map or family-eligibility core logic.
- Preserve VERSION=1.0.62b because VERSION is part of the rich-option shard
  fingerprint. This allows the 193 completed current shards to be reused.
- Track adapter/runtime output separately as v1.0.63.
- Prohibit READY when candidate_basis_row_count == 0 or no decision row has
  a candidate.
- Do not mutate the workflow tracker.

Expected work queue
-------------------
selected symbols:      193
reused symbol shards:  193
pending symbol shards: 0

Run
---
From repository root after extracting this package into the repository:

powershell -ExecutionPolicy Bypass -File .\tools\workflow\eligibility\run_stage04_execution_alias_repair_v1063.ps1

Acceptance
----------
Do not advance the workflow tracker yet. Inspect the v1.0.63 compact result.
The universal technical missing-field pattern should disappear, and the
candidate basis must be non-zero before Stage 04 can be accepted.
