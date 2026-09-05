SignalForge closed Forecast -> existing Opportunity handoff revalidation
v1.0.408

Prerequisite
------------
v1407:
    V1406_SOURCE_TERM_BLOCKER_CLEARED_NONEXECUTABLE_LEXICAL_REFERENCES_ONLY

v1407 proves:
    Stage 03 executable strategy-family authority refs = 0
    core Opportunity executable strategy-family authority refs = 0
    the two v1406 textual hits are string literals only
    strategy_family_logic = "none"
    strategy_family_logic_used = True assignments = 0

Purpose
-------
Revalidate the original v1404 handoff using v1407 semantic clearance.

v1404 already proved:
    Opportunity rows = 965
    symbols = 193
    horizons = 5/10/20/40/60
    unique keys = 965
    duplicate keys = 0

    Opportunity vs Forecast:
        matched = 965
        missing = 0
        extra = 0

    Opportunity vs physical Forecast sidecar:
        matched = 965
        missing = 0
        extra = 0

The only v1404 blocker was naive field-name classification. v1407 clears
that blocker by executable semantics.

v1408 does not rescan the repository or rebuild Opportunity.

Architecture
------------
Forecast:
    quantitative authority

Opportunity:
    characterization/context

Forecast and Opportunity remain separate inputs to bounded Construction/Search.

Opportunity does not absorb the new physical Forecast sidecar.

No Forecast mutation.
No Opportunity mutation.
No workflow/current mutation.

Success
-------
    CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_COMPATIBLE_REUSE_ACCEPTED

Next
----
    DOCUMENT_CLOSED_FORECAST_TO_EXISTING_OPPORTUNITY_HANDOFF_COMPATIBILITY
