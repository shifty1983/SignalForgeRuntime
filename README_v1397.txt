SignalForge Forecast 2026-08-27 zero-change physical output derivative
v1.0.397

Prerequisite
------------
v1396:
    CURRENT_2026_08_27_FORECAST_PHYSICAL_POLICY_APPLICATION_BOUND

Locked policy
-------------
v1395 locked:
    ZERO_CHANGE_FALLBACK for all 15 physical calibration cells

Purpose
-------
Materialize the current-date physical Forecast outputs without mutating the
frozen v1.4.8 Forecast authority.

The output is a separate 965-row JSONL sidecar keyed by:

    symbol
    decision_date
    horizon_days

Each row contains:

    physical_forecast:
        atm_iv_change: 0.0
        skew_25delta_iv_change: 0.0
        atm_term_slope_change: 0.0

plus provenance linking the row to:
    v1395 policy lock
    v1396 application contract
    frozen current Forecast SHA
    source line number

Why a sidecar
-------------
The accepted application mode is:

    ADDITIVE_SEPARATE_PHYSICAL_OUTPUT_SURFACE

The frozen Forecast descriptor fields retain their existing semantics and are
never overwritten:

    forecast.implied_volatility_change
    forecast.skew_forecast
    forecast.term_structure_forecast

This stage verifies:
    965 sidecar rows
    193 symbols
    horizons 5/10/20/40/60
    965 unique (symbol, decision_date, horizon_days) keys
    zero duplicate join keys
    zero source physical fields
    source Forecast hash/size/mtime unchanged

No in-place Forecast mutation.
No workflow/current mutation.

Success:
    CURRENT_2026_08_27_ZERO_CHANGE_PHYSICAL_OUTPUT_DERIVATIVE_MATERIALIZED

Next:
    VALIDATE_2026_08_27_PHYSICAL_OUTPUT_SIDECAR_JOIN_AND_SEMANTICS
