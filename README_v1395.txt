SignalForge Forecast corrected physical calibration policy lock
v1.0.395

Prerequisite
------------
v1394:
    CORRECTED_V1333_OOS_CALIBRATION_15_CELL_POLICY_VALIDATED

Observed prespecified result
----------------------------
    calibrated model cells:       0 / 15
    zero-change fallback cells:  15 / 15

Every calibrated model has aggregate OOS RMSE >= zero-change.
Under the prespecified selector, every cell therefore selects:

    ZERO_CHANGE_FALLBACK

This result is accepted as evidence.
Do not tune around it.

Purpose
-------
Create the immutable evidence lock for the corrected physical Forecast
calibration policy.

The lock:
    verifies all 15 coordinate x horizon cells
    verifies each selected policy is ZERO_CHANGE_FALLBACK
    verifies each reported RMSE improvement is strictly negative
    verifies no threshold search, post-hoc tuning, or model refit occurred
    hashes v1393/v1394 calibration evidence and the logical panel manifest
    freezes the 15-cell map

Governance
----------
The 0/15 result does NOT authorize:
    threshold changes
    cell-specific acceptance rules
    feature changes
    ridge-alpha changes
    refitting until a cell wins
    reopening the panel or targets

A future policy change requires a new prespecified Forecast version.

This stage does NOT:
    apply outputs to the 2026-08-27 Forecast
    mutate current-date Forecast
    mutate workflow/current

Success:
    CORRECTED_PHYSICAL_FORECAST_CALIBRATION_15_CELL_POLICY_LOCKED

Next:
    BIND_2026_08_27_CURRENT_FORECAST_PHYSICAL_POLICY_APPLICATION
