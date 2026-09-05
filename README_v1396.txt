SignalForge Forecast 2026-08-27 physical policy application binding
v1.0.396

Prerequisite
------------
v1395:
    CORRECTED_PHYSICAL_FORECAST_CALIBRATION_15_CELL_POLICY_LOCKED

Locked physical policy
----------------------
All 15 physical calibration cells select:

    ZERO_CHANGE_FALLBACK

This gate does NOT apply that policy yet.

Purpose
-------
Bind the exact 2026-08-27 current Forecast authority and its schema before
creating any physical-output derivative.

The binder:
    verifies the v1395 lock
    inspects workflow/current references
    inspects artifacts/current_run/02_forecast
    uses a narrow current-run filename fallback only when needed
    binds the unique current Forecast with:
        965 rows
        193 symbols
        horizons 5/10/20/40/60
        decision date 2026-08-27
    binds decision_date / symbol / horizon paths
    binds the existing descriptor fields:
        implied_volatility_change
        skew_forecast
        term_structure_forecast
    records whether physical coordinate names already exist
    scans forecasting source only for exact semantic field-name hits

Critical preservation rule
--------------------------
The accepted physical outputs must NOT overwrite:

    implied_volatility_change
    skew_forecast
    term_structure_forecast

Those frozen Forecast fields retain their existing semantics.

The locked physical policy is applied separately as:

    atm_iv_change:
        5/10/20/40/60 -> 0.0

    skew_25delta_iv_change:
        5/10/20/40/60 -> 0.0

    atm_term_slope_change:
        5/10/20/40/60 -> 0.0

Required application mode:
    ADDITIVE_SEPARATE_PHYSICAL_OUTPUT_SURFACE

No current Forecast mutation.
No physical output application.
No workflow/current mutation.

Success:
    CURRENT_2026_08_27_FORECAST_PHYSICAL_POLICY_APPLICATION_BOUND

Next:
    BUILD_2026_08_27_CURRENT_FORECAST_ZERO_CHANGE_PHYSICAL_OUTPUT_DERIVATIVE
