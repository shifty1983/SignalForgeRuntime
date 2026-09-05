SignalForge Forecast v1332 streaming 31-date sidecar CLI recovery
v1.0.381

Observed v1380 failure
----------------------
The v1380 ephemeral derivative passed its AST and streaming-scope preflight, then
argparse exited with code 2 because the frozen v1332 producer requires:

    --repo REPO

v1380 invoked the derivative without that argument.

v1381 scope
-----------
This is a narrow execution recovery. It does NOT redesign the sidecar.

It reuses:
    v1380 exact 31-date forecast_files filter
    v1380 panel_path redirect
    v1380 unchanged streaming row construction/join/chronology logic

It fixes:
    invocation -> add --repo <repository>

Additional safety:
    The producer's summary_path is redirected to the v1381 artifact root so the
    old v1332 artifact directory remains read-only.

Validation:
    exact 31 additive decision dates
    exact old-panel JSONL schema
    symbol / decision_date / horizon complete
    no duplicate symbol/date/horizon keys
    target_realization_date chronology valid
    entire old v1332 artifact root unchanged
    frozen producer unchanged
    v1314 target unchanged

No full v1332 rebuild.
No historical Forecast replay.
No workflow/current mutation.

Success next gate:
    VALIDATE_LOGICAL_COMBINED_V1332_PLUS_V1380_SIDECAR_CALIBRATION_PANEL
