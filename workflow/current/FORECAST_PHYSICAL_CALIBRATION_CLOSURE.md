# Forecast Physical Calibration Closure

Status: **COMPLETE_ACCEPTED**

Decision:
`FORECAST_PHYSICAL_CALIBRATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED`

Forecast overall status remains: **ACTIVE_UPDATE**

Downstream advance authorized: **False**

## Scope

This closure records the accepted physical Forecast calibration policy and its
current-date application for decision date `2026-08-27`.

The calibration evidence selected:

- `CALIBRATED_MODEL`: **0 / 15 cells**
- `ZERO_CHANGE_FALLBACK`: **15 / 15 cells**
- selector: aggregate OOS RMSE
- threshold search: false
- post-hoc tuning: false
- model refit: false

The accepted live physical behavior for this Forecast version is therefore:

- `atm_iv_change` = `0.0`
- `skew_25delta_iv_change` = `0.0`
- `atm_term_slope_change` = `0.0`

for horizons `5 / 10 / 20 / 40 / 60`.

## Current-date application

The physical outputs are carried in a separate additive surface keyed by:

`(symbol, decision_date, horizon_days)`

Accepted current-date coverage:

- decision date: `2026-08-27`
- rows: `965`
- symbols: `193`
- horizons: `5 / 10 / 20 / 40 / 60`
- matched join keys: `965`
- missing join keys: `0`
- extra join keys: `0`

The frozen v1.4.8 Forecast authority is not mutated.

The following existing Forecast descriptor fields retain their frozen semantics
and are not overwritten:

- `forecast.implied_volatility_change`
- `forecast.skew_forecast`
- `forecast.term_structure_forecast`

## Evidence

- v1393 corrected expanding walk-forward calibration materialization:
  `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_forecast_v1333_logical_two_file_calibration_execution_v1393\forecast_v1333_logical_two_file_calibration_execution_v1393.json`
- v1394 corrected 15-cell OOS validation:
  `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_forecast_corrected_v1333_oos_calibration_validation_v1394\forecast_corrected_v1333_oos_calibration_validation_v1394.json`
- v1395 corrected physical calibration policy lock:
  `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_forecast_corrected_physical_calibration_policy_lock_v1395\corrected_physical_forecast_calibration_policy_lock_v1395.json`
- v1397 current-date zero-change physical-output derivative:
  `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_forecast_2026_08_27_zero_change_physical_output_derivative_v1397\forecast_2026_08_27_zero_change_physical_output_derivative_v1397.json`
- v1398 exact sidecar join and semantics validation:
  `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_forecast_2026_08_27_physical_output_sidecar_validation_v1398\forecast_2026_08_27_physical_output_sidecar_validation_v1398.json`
- v1398 join manifest:
  `C:\Users\02011715\Documents\SignalForgeRuntime\artifacts\current_run\04_forecast_2026_08_27_physical_output_sidecar_validation_v1398\forecast_2026_08_27_physical_output_join_manifest_v1398.json`

## Governance

This closure does not reopen:

- physical surface / target semantics
- corrected historical v1.4.8 materialization
- the frozen Forecast descriptor semantics

It does not introduce Strategy Family Eligibility or use historical expectancy
as a live selector.

The 0/15 calibration outcome is accepted evidence and is not a basis for
post-hoc retuning.

## Next gate

`FINAL_FORECAST_LAYER_DOCUMENTED_CLOSURE`

Do not advance to Opportunity or Construction until Forecast overall is
explicitly documented and marked `COMPLETE_ACCEPTED`.
