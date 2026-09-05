# Forecast Layer Closure

Status: **COMPLETE_ACCEPTED**

Decision:
`FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED`

Downstream advance authorized: **True**

## Accepted Forecast sublayers

### Physical surface / target semantics
Status: `COMPLETE_ACCEPTED`

Accepted evidence includes:
- 1317-date physical authority
- full 15-key physical target contract
- terminal physical date `2026-08-27`

### Corrected historical v1.4.8 materialization
Status: `COMPLETE_ACCEPTED`

Accepted scope:
- required dates: `1313`
- last required date: `2026-08-21`
- physical all-date terminal: `2026-08-27`
- right-censored dates:
  `2026-08-24 / 2026-08-25 / 2026-08-26 / 2026-08-27`

### Physical calibration
Status: `COMPLETE_ACCEPTED`

Corrected expanding walk-forward OOS result:
- calibrated model cells: `0 / 15`
- zero-change fallback cells: `15 / 15`

The 0/15 result is accepted as evidence without post-hoc tuning.

Live physical behavior for this Forecast version:
- `atm_iv_change = 0.0`
- `skew_25delta_iv_change = 0.0`
- `atm_term_slope_change = 0.0`
for horizons `5 / 10 / 20 / 40 / 60`.

## Current Forecast contract

- decision date: `2026-08-27`
- rows: `965`
- symbols: `193`
- horizons: `5 / 10 / 20 / 40 / 60`
- physical sidecar exact join coverage: `965 / 965`

Physical outputs are carried in an additive sidecar. The frozen v1.4.8
Forecast authority is not rewritten.

The following descriptor fields retain their frozen semantics:
- `forecast.implied_volatility_change`
- `forecast.skew_forecast`
- `forecast.term_structure_forecast`

## Live stage authority

Canonical live status:
`signalforge_current_stage_status.json -> stages.1.status`

Value:
`COMPLETE_ACCEPTED`

v1403 does not change this value because it is already final.

Historical closure fields such as
`forecast_update_closures.*.forecast_overall_status` remain historical facts
and are not treated as live stage status.

## Governance

- Strategy Family Eligibility is not in the live path.
- Historical expectancy is not the primary live ranking/filter mechanism.
- No post-hoc calibration tuning was used.
- The frozen v1.4.8 Forecast was not mutated.
- Historical closure status fields were not rewritten.

## Next gate

`VERIFY_EXISTING_OPPORTUNITY_HANDOFF_FROM_CLOSED_FORECAST`

Forecast is now closed. This authorizes leaving Forecast, but it does not
itself modify Opportunity or resume Construction.
