SignalForge Forecast v1332 31-date additive calibration panel sidecar
v1.0.377

Creates only the 31 corrected calibration-panel dates using an ephemeral
derivative of the frozen v1332 producer.

Hard safety:
- exact frozen producer SHA required
- target input patch must be unique if needed
- output literal patch must be unique
- output row-list binding must be unique
- exact 31-date additive set derived from v1256 -> v1358
- original v1332 panel remains untouched
- original producer remains untouched
- v1314 targets remain untouched
- no full v1332 rebuild
- no historical Forecast replay
- no workflow/current mutation

If any patch point is ambiguous, the runner stops before executing the
ephemeral derivative.

Success:
V1332_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY

Next:
VALIDATE_COMBINED_OLD_V1332_PLUS_31_DATE_SIDECAR_CALIBRATION_PANEL_CONTRACT
