SignalForge Stage 04 availability-count repair v1.0.65

What failed
-----------
v1.0.64 correctly repaired the feature-native availability contract from
booleans to the required string states:

    available
    constrained
    missing

The runner then failed before eligibility evaluation because its diagnostic
availability_counts still attempted:

    sum(availability["asset"].values())

Those values are now strings, so Python cannot add them to an integer.

Repair
------
Only the diagnostic availability counts are changed.

A feature counts as present when its state is:
    available
    constrained

A feature does not count as present when its state is:
    missing

No map, family, execution, candidate, option, source, or tracker semantics
change.

The rich-option shard fingerprint VERSION remains v1.0.62b, so all 193
current rich-option shards should be reused.

Expected start
--------------
selected symbols:      193
reused symbol shards:  193
pending symbol shards: 0

The strengthened zero-candidate physical gate remains active.
