SignalForge Stage 04 availability-state contract repair v1.0.64

Root cause
----------
The existing feature-native strategy-map helper _feature() does not treat
availability as a boolean. It expects the exact state vocabulary:

    available
    constrained
    missing

The current Stage 04 adapter constructed nested availability maps with boolean
values. Therefore a physically present value such as:

    availability["option"]["expiration_count"] = True

became the text "true" inside _feature(), which is not an allowed availability
state and was intentionally normalized by the core to "missing".

This explains why the v1.0.63 feature row visibly contained all execution
values while all 1,930 strategy evaluations still reported missing_* blockers.

Repair
------
Normalize nested asset/option/regime availability before calling the existing
strategy maps:

    True  -> "available"
    False -> "missing"

If an existing value is already "available", "constrained", or "missing", it
is preserved.

Unchanged
---------
- strategy-map core
- family-eligibility core
- economic-score policy
- execution-feasibility policy
- candidate-generation policy
- source data
- normalized authority binding
- tracker

The rich-option shard fingerprint VERSION remains v1.0.62b, so all 193
completed current symbol shards should be reused without recomputation.

Expected start
--------------
selected symbols:      193
reused symbol shards:  193
pending symbol shards: 0

Expected semantic change
------------------------
The universal technical blockers:
    missing_expiration_count
    missing_liquidity_state
    missing_spread_state
    missing_strike_count
    missing_term_structure

should disappear wherever those values are physically present. Real execution
blockers such as illiquid_or_sparse, wide_spreads, insufficient depth, etc.,
should remain.

The strengthened zero-candidate physical gate from v1.0.63 is preserved.
