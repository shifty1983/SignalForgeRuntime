SignalForge Forecast final layer semantic workflow closure
v1.0.403

Prerequisite
------------
v1402:
    PRIOR_FORECAST_SUBLAYERS_SEMANTICALLY_BOUND_COMPLETE_ACCEPTED

v1402 proves:
    physical surface / target closure = COMPLETE_ACCEPTED
    historical v1.4.8 materialization closure = COMPLETE_ACCEPTED
    physical calibration closure = COMPLETE_ACCEPTED
    live Forecast stage path = stages.1.status
    live Forecast stage status = COMPLETE_ACCEPTED

Purpose
-------
Finalize the Forecast layer using the actual semantic closure records.

Important correction from v1400/v1401
-------------------------------------
The final closure does NOT require exact historical decision strings.

The canonical live stage is already COMPLETE_ACCEPTED and v1403 does not
rewrite it.

Historical closure records are retained exactly as historical facts.

v1403:
    verifies v1402 semantic closure proof
    verifies current-date physical sidecar 965/965 join
    verifies physical calibration 0/15 -> zero-change fallback 15/15
    verifies live stages.1.status is already COMPLETE_ACCEPTED
    stages additive final closure metadata in all four JSON authorities
    appends final marked README/DECISIONS sections
    creates workflow/current/FORECAST_LAYER_CLOSURE.md
    atomically promotes with rollback
    post-validates live stage and historical closure records remain intact

This final closure authorizes:
    downstream_advance_authorized = True

It does NOT:
    modify Opportunity
    resume Construction
    mutate frozen v1.4.8 Forecast
    rewrite historical closure status fields

Success
-------
    FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED

Next
----
    VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST
