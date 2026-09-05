SignalForge Forecast v1332 exact producer/join binding
v1.0.375

Purpose
-------
v1374 found four textual references to v1332, but only one is the actual panel
producer:

  tools/workflow/forecasting/run_physical_forecast_calibration_panel_binding_v1332.py

The other references are:
  v1333 - downstream calibration consumer
  v1373 - corrected calibration input preflight
  v1374 - storage/schema binding preflight

v1375 binds the exact producer directly and inspects:
  - producer SHA
  - output path reference
  - producer functions
  - input/output source lines
  - row-construction functions
  - join/lookup logic
  - chronology fields
  - actual v1332 panel schema sample

Expected exact panel join contract:
  symbol
  decision_date
  horizon

Expected chronology fields:
  decision_date
  target_realization_date

No panel mutation.
No full v1332 rebuild.
No historical Forecast replay.
No stale v1334 interpretation.
No workflow/current mutation.

Success next gate:
  BUILD_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_FROM_EXACT_V1332_PRODUCER
