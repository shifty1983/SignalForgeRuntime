SignalForge closed Forecast -> existing Opportunity handoff validation
v1.0.404

Prerequisite
------------
v1403:
    FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED
    forecast_overall_status = COMPLETE_ACCEPTED
    downstream_advance_authorized = True

Purpose
-------
Verify whether the existing documented Opportunity artifact can be reused
against the newly closed Forecast contract.

This is READ ONLY.

Existing Opportunity authority
------------------------------
    artifacts/current_run/03_opportunity/
    signalforge_forecast_native_opportunity_v1519.jsonl

Expected current-date shape
---------------------------
    decision date: 2026-08-27
    rows:          965
    symbols:       193
    horizons:      5 / 10 / 20 / 40 / 60

Compatibility checks
--------------------
1. Bind the existing Opportunity stage from workflow/current stage status.
2. Require the Opportunity stage to already be COMPLETE_ACCEPTED.
3. Require exact 965-key Opportunity alignment to the closed Forecast.
4. Require exact 965-key Opportunity alignment to the physical Forecast
   sidecar.
5. Reject duplicate/missing/extra keys.
6. Reject embedded Strategy Family Eligibility / strategy-selection /
   construction-authority key paths.
7. Require Opportunity NOT to embed the new physical Forecast fields.

Architecture interpretation
---------------------------
Forecast remains the quantitative authority.

Opportunity remains characterization/context.

The newly accepted physical Forecast fields remain a separate Forecast surface;
Opportunity does not need to absorb them because bounded Construction/Search
will receive Forecast + Opportunity as separate inputs.

No Opportunity rebuild is authorized merely because the physical Forecast
sidecar now exists.

No Forecast mutation.
No Opportunity mutation.
No workflow/current mutation.

Success
-------
    CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_COMPATIBLE_REUSE

Next
----
    DOCUMENT_CLOSED_FORECAST_TO_EXISTING_OPPORTUNITY_HANDOFF_COMPATIBILITY
