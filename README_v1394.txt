SignalForge Forecast corrected v1333 OOS calibration validation
v1.0.394

Prerequisite
------------
v1393:
    V1333_LOGICAL_TWO_FILE_EXPANDING_WALK_FORWARD_CALIBRATION_MATERIALIZED

Purpose
-------
Validate and interpret the corrected OOS calibration evidence for all
15 physical Forecast cells:

    3 coordinates
        atm_iv_change
        skew_25delta_iv_change
        atm_term_slope_change

    x 5 horizons
        5 / 10 / 20 / 40 / 60

Prespecified cell selector
--------------------------
For each cell:

    CALIBRATED_MODEL
        iff aggregate OOS RMSE(calibrated) < aggregate OOS RMSE(zero-change)

    otherwise:
        ZERO_CHANGE_FALLBACK

Tie:
    ZERO_CHANGE_FALLBACK

This is intentionally simple and fixed before inspecting the results.
There is:
    no threshold search
    no minimum-improvement tuning
    no post-hoc cell-specific rule
    no refit

Confirmation / uncertainty diagnostics
--------------------------------------
Reported but NOT used to change selection:
    MAE improvement vs zero
    mean signed error / bias
    count of OOS dates
    fraction of dates where calibrated SSE < zero SSE
    median daily SSE improvement

Validation
----------
The script:
    reads v1393 calibrator result
    reads v1393 daily OOS metrics CSV
    independently aggregates each cell
    reconciles aggregate metrics to v1333 oos_summary
    requires all 15 cells
    requires n > 0 for all 15 cells
    creates a deterministic 15-cell policy artifact

This stage validates/interprets OOS evidence.
It does NOT yet mark the calibration policy immutable/accepted.
It does NOT apply physical outputs to 2026-08-27 Forecast.
It does NOT mutate workflow/current.

Success:
    CORRECTED_V1333_OOS_CALIBRATION_15_CELL_POLICY_VALIDATED

Next:
    LOCK_CORRECTED_PHYSICAL_FORECAST_CALIBRATION_CELL_POLICY
