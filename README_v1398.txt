SignalForge Forecast 2026-08-27 physical output sidecar validation
v1.0.398

Prerequisite
------------
v1397:
    CURRENT_2026_08_27_ZERO_CHANGE_PHYSICAL_OUTPUT_DERIVATIVE_MATERIALIZED

Purpose
-------
Independently validate the 2026-08-27 physical Forecast sidecar before
documenting/closing the Forecast physical calibration sublayer.

Validation contract
-------------------
Rebuild the current-date keyset from the frozen Forecast authority and prove:

    source rows:                965
    source symbols:             193
    source horizons:            5/10/20/40/60
    source duplicate keys:      0

    sidecar rows:               965
    sidecar symbols:            193
    sidecar horizons:           5/10/20/40/60
    sidecar duplicate keys:     0

Exact 1:1 join on:
    (symbol, decision_date, horizon_days)

Require:
    missing sidecar keys:       0
    extra sidecar keys:         0
    matched keys:               965

Physical semantics
------------------
Every sidecar row must contain exactly:

    physical_forecast:
        atm_iv_change:              0.0
        skew_25delta_iv_change:     0.0
        atm_term_slope_change:      0.0

All values must be finite exact zero.

Policy/provenance
-----------------
Every row must carry:

    mode: ZERO_CHANGE_FALLBACK
    selector_metric: aggregate_oos_rmse
    exact v1395 lock SHA
    exact v1396 application-contract SHA
    exact frozen Forecast path
    exact frozen Forecast SHA
    source_line_number matching that join key in the source

Preservation
------------
The frozen Forecast remains unchanged.

The frozen descriptor fields retain their distinct semantics:
    forecast.implied_volatility_change
    forecast.skew_forecast
    forecast.term_structure_forecast

The source must still contain none of the new physical field names.

This stage does NOT mutate workflow/current.

Success:
    CURRENT_2026_08_27_PHYSICAL_OUTPUT_SIDECAR_JOIN_AND_SEMANTICS_VALIDATED

Next:
    DOCUMENT_AND_CLOSE_FORECAST_PHYSICAL_CALIBRATION_SUBLAYER
