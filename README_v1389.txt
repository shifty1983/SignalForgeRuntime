SignalForge Forecast v1333 logical-panel calibrator binding
v1.0.389

Prerequisite
------------
v1388:
    V1332_PLUS_V1383_LOGICAL_COMBINED_CALIBRATION_PANEL_READY

Purpose
-------
Bind the existing v1333 expanding walk-forward physical Forecast calibrator
before allowing any corrected calibration execution.

This stage is READ ONLY.

It inspects:
    exact v1333 producer SHA
    CLI arguments
    panel input path/binding
    file read behavior
    single-file vs multi-file support
    target_realization_date / prediction_decision_date chronology conditions
    3 physical target coordinates
    5 horizons
    calibration / expanding walk-forward logic
    zero-change baseline / fallback logic
    output/evidence paths
    eager materialization behavior

No logical panel mutation.
No v1333 source mutation.
No calibration execution.
No model fitting.
No historical Forecast replay.
No workflow/current mutation.

Expected successful decision:
    V1333_CALIBRATOR_INPUT_CHRONOLOGY_CELL_AND_BASELINE_SEMANTICS_BOUND

If v1333 is still single-panel-path only, the expected next gate is:
    CREATE_EPHEMERAL_V1333_LOGICAL_TWO_FILE_STREAM_ADAPTER

The adapter must preserve statistical semantics:
    same cell construction
    same expanding walk-forward chronology
    same zero-change baseline
    same model/fallback selection
    only the input iterator changes from one file to the accepted two-file
    logical manifest.
