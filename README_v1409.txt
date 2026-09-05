SignalForge Forecast -> Opportunity handoff workflow closure
v1.0.409

Prerequisite
------------
v1408:
    CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_COMPATIBLE_REUSE_ACCEPTED

Accepted interface evidence
---------------------------
Forecast:
    COMPLETE_ACCEPTED
    quantitative authority

Opportunity:
    COMPLETE_ACCEPTED
    existing v1.5.19 artifact retained
    characterization/context
    rebuild required = false

Alignment:
    Opportunity <-> Forecast
        matched 965
        missing 0
        extra 0

    Opportunity <-> physical Forecast sidecar
        matched 965
        missing 0
        extra 0

Semantic clearance:
    Strategy Family Eligibility authority = false
    strategy-family selection authority = false
    Construction authority in Opportunity = false

Purpose
-------
Document and close the Forecast -> Opportunity interface in workflow/current.

v1409 updates the six existing workflow/current authorities and creates:

    workflow/current/FORECAST_OPPORTUNITY_HANDOFF_CLOSURE.md

Safety
------
    staged before promotion
    additive JSON closure block only
    append-only marked Markdown
    live Forecast/Opportunity stage statuses are not changed
    atomic promotion with rollback
    post-promotion validation

This does NOT reopen Forecast or Opportunity.
This does NOT rebuild Opportunity.
This does NOT resume the old full-Cartesian Construction path.

Success
-------
    FORECAST_TO_OPPORTUNITY_HANDOFF_DOCUMENTED_COMPLETE_ACCEPTED

Next
----
    BIND_BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT

The next Construction/Search path must be bounded and Forecast-conditioned,
with Forecast + Opportunity passed as separate inputs. Strategy Family
Eligibility remains outside the live path.
