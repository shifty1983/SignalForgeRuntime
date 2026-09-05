SignalForge Opportunity Stage 03 strategy-family executable reference
reconciliation v1.0.407

Why v1406 blocked
-----------------
v1406 has only one blocker:

    producer_contains_strategy_eligibility_or_selector_terms:
    tools/workflow/opportunity/run_stage03_opportunity_v1059.py

The scan reported exactly two textual matches.

All row-level evidence remains clean:

    matrix_metadata.strategy_family:
        non-null = 0 / 965

    strategy_family_bias:
        non-null = 0 / 965

    provenance.strategy_family_logic:
        "none" = 965 / 965

    tracker family gate count:
        0

Purpose
-------
Determine whether the two textual matches in the current Stage 03 producer
are executable Python authority references or merely strings/comments.

This script uses:
    Python tokenize
    Python AST

It independently checks:
    NAME tokens
    Call nodes
    Name nodes
    Attribute nodes
    Import / ImportFrom nodes

for these authority terms:

    strategy_family_eligibility
    eligible_strategy
    strategy_eligibility
    build_strategy_family_eligibility
    select_strategy_family
    strategy_family_selector

A lexical occurrence is cleared only if:
    Stage 03 AST executable authority hits = 0
    Stage 03 executable NAME-token hits = 0
    core Opportunity AST executable authority hits = 0
    all Stage 03 lexical-hit lines are explained by STRING/COMMENT tokens
    Stage 03 still explicitly emits strategy_family_logic = "none"
    Stage 03 does not set strategy_family_logic_used = True

This is READ ONLY.

Success
-------
    V1406_SOURCE_TERM_BLOCKER_CLEARED_NONEXECUTABLE_LEXICAL_REFERENCES_ONLY

Next
----
    REVALIDATE_CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_WITH_V1407_CLEARANCE
