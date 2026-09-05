SignalForge Forecast prior sublayer semantic closure binding
v1.0.402

Why v1401 blocked
-----------------
v1401 proved the two earlier Forecast sublayers are NOT documented using the
exact decision strings assumed by v1400/v1401.

But signalforge_current_stage_status.json already contains their accepted
closure records:

    forecast_physical_surface_target_closure_v1315

    forecast_update_closures
        -> historical_v148_materialization

and contains:

    forecast_physical_calibration_closure_v1399

The correct final-closure proof is semantic, not an exact-string lookup.

Purpose
-------
Bind the actual workflow/current closure records and prove their accepted
scope before final Forecast closure.

Required semantic bindings
--------------------------
Physical surface / target:
    closure key = forecast_physical_surface_target_closure_v1315
    status = COMPLETE_ACCEPTED
    contains evidence of 1317-date physical authority
    contains evidence of 15 target keys
    contains 2026-08-27 terminal evidence

Historical v1.4.8 materialization:
    path = forecast_update_closures.historical_v148_materialization
    status = COMPLETE_ACCEPTED
    required date count = 1313
    last required date = 2026-08-21
    physical all-date terminal = 2026-08-27
    right-censored dates =
        2026-08-24
        2026-08-25
        2026-08-26
        2026-08-27

Physical calibration:
    closure key = forecast_physical_calibration_closure_v1399
    status = COMPLETE_ACCEPTED
    calibrated model cell count = 0
    zero-change fallback cell count = 15

Live Forecast stage:
    bind only root stages[]
    exact expected live status path = stages.1.status
    status = COMPLETE_ACCEPTED

Historical closure metadata is excluded from live-stage status binding.

This package is READ ONLY.
No workflow/current mutation.

Success:
    PRIOR_FORECAST_SUBLAYERS_SEMANTICALLY_BOUND_COMPLETE_ACCEPTED

Next:
    FINALIZE_FORECAST_LAYER_CLOSURE_FROM_SEMANTIC_CLOSURE_RECORDS
