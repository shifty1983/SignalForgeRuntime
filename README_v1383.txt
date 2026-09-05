SignalForge Forecast v1332 streaming 31-date sidecar execution recovery
v1.0.383

Inputs
------
v1380:
    accepted static streaming binding
    exact 31-date forecast_files filter
    streaming row construction unchanged

v1382:
    exact producer artifact output root = out_dir
    result_path is derived from out_dir
    panel_path is independently redirected
    two "unsafe sinks" are row serialization calls:
        out.write(output_row)
        json.dumps(output_row)
    not independent filesystem destinations

v1383 changes
-------------
Starting from the AST-valid v1380 derivative:

1. Redirect COMPLETE `out_dir` assignment into the fresh v1383 artifact root.
2. Redirect COMPLETE `panel_path` assignment into that same root.
3. Redirect COMPLETE `result_path` assignment to a v1383 producer-evidence file.
4. Preserve the exact v1380 31-date `forecast_files` scope guard.
5. Preserve the existing producer streaming row construction, target join,
   chronology, and serialization.
6. Invoke with required:
       --repo <repository>

Validation
----------
exact 31 additive decision dates
exact old-v1332 JSONL schema
no missing or duplicate symbol/date/horizon join keys
valid target_realization_date chronology
producer result ready / zero blockers / 31 partitions
entire old v1332 root unchanged
frozen producer unchanged
v1314 target unchanged

No full v1332 rebuild.
No historical Forecast replay.
No workflow/current mutation.

Success next gate:
    VALIDATE_LOGICAL_COMBINED_V1332_PLUS_V1383_CALIBRATION_PANEL
