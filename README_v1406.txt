SignalForge Opportunity strategy-family authority clearance
v1.0.406

Prerequisite
------------
v1405:
    V1404_STRATEGY_FAMILY_FLAGGED_PATHS_SEMANTICALLY_PROFILED

Observed v1405 evidence
-----------------------
Across all 965 Opportunity rows:

    features.state.features.matrix_metadata.strategy_family
        non-null values: 0
        null/absent values: 965
        authority-bearing values: 0

    features.state.features.strategy_family_bias
        non-null values: 0
        null/absent values: 965
        authority-bearing values: 0

    provenance.strategy_family_logic
        present: 965
        unique values: 1
        value: "none" on all 965 rows

Direct current Opportunity producer evidence includes:

    "strategy_family_logic": "none"

and the stage tracker records:

    "strategy_family_logic_used": False

Purpose
-------
Make the semantic clearance decision that v1405 intentionally did not make.

v1406 checks:
    exact v1405 965-row field profiles
    exact uniform "none" provenance
    current Opportunity stage producer source
    core Opportunity forecast_native source
    stage03 tracker semantics

It rejects clearance if:
    any flagged data field carries a non-null strategy-family value
    provenance.strategy_family_logic is anything except "none"
    an Opportunity producer assigns non-none family logic
    an Opportunity producer invokes strategy-family eligibility/selection
    the tracker uses strategy_family_logic_used as a gate/selector

Old strategy-family logic elsewhere in the repository is not sufficient to
block this handoff when it is not invoked by the current Opportunity producer.

This stage is READ ONLY.

Success
-------
    V1404_STRATEGY_FAMILY_BLOCKER_CLEARED_NO_LIVE_OPPORTUNITY_AUTHORITY

Interpretation
--------------
    strategy family eligibility authority = False
    strategy family selection authority   = False
    construction authority                = False
    Opportunity role                      = CHARACTERIZATION_CONTEXT
    Opportunity rebuild required          = False

Next
----
    REVALIDATE_CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_WITH_SEMANTIC_CLEARANCE
