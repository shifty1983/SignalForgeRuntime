SignalForge Forecast final layer workflow closure
v1.0.400

Prerequisite
------------
The three Forecast sublayers must already be documented COMPLETE_ACCEPTED:

    physical surface / target semantics
    corrected historical v1.4.8 materialization
    physical calibration

v1399 must have closed the physical calibration sublayer while leaving:
    Forecast overall = ACTIVE_UPDATE
    downstream advance authorized = False

Purpose
-------
Close the Forecast layer itself.

This is not a metadata-only closure.

v1400:
    verifies all three accepted sublayer decision records are present in
    workflow/current
    finds concrete artifact evidence for each accepted decision
    binds the canonical Forecast status in
        signalforge_current_stage_status.json
    binds any additional canonical Forecast status locations in workflow JSON
    stages those statuses as COMPLETE_ACCEPTED
    adds a final Forecast closure block to all JSON workflow authorities
    appends final marked sections to README.md and DECISIONS.md
    creates workflow/current/FORECAST_LAYER_CLOSURE.md
    validates staged changes
    atomically promotes them with rollback protection
    post-validates the live stage-status authority

Critical safety
---------------
The script refuses promotion if it cannot bind exactly one canonical Forecast
status in signalforge_current_stage_status.json.

Historical sublayer closure blocks are excluded from status mutation. Their
recorded ACTIVE_UPDATE values remain historical facts about when those
sublayers were closed.

Only bound live Forecast status fields are changed to COMPLETE_ACCEPTED.

Success
-------
    FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED
    forecast_overall_status = COMPLETE_ACCEPTED
    downstream_advance_authorized = True

Next gate
---------
    VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST

This authorizes leaving Forecast, but it does not itself modify Opportunity or
resume Construction.
