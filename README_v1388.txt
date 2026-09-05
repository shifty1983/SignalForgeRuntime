SignalForge Forecast logical combined calibration panel sparse-target reconciliation
v1.0.388

Observed v1387 blocker
----------------------
    old_panel_available_labels_incomplete

This blocker came from the v1387 validator requiring all three physical target
coordinates to be non-null whenever a target_realization_date exists.

That is stricter than the accepted v1332 producer contract.

Accepted v1332 correction
-------------------------
The v1332 producer evidence explicitly records the v1331 correction:

    allow per-row sparse target keys / missing coordinates
    require file-wide union/presence contract
    semantic_change = False

Therefore a row with an observed future date can legitimately have 1, 2, or 3
physical coordinates available. Calibration is cell-specific.

Correct semantics
-----------------
Row-level realization:
    target_realization_date may exist even if one or more physical target
    coordinates are null.

Coordinate-level label availability:
    for a given coordinate/horizon cell:
        target scalar must be non-null
        AND later training must enforce
            target_realization_date < prediction_decision_date

Strong unavailable rule:
    if target_realization_date is null, all physical target coordinates must
    be null.

v1388
-----
Re-scans old v1332 and accepted v1383 sidecar read-only and validates:
    schema parity
    exact target-key contract on every row
    no duplicate/missing join keys
    zero cross-file decision-date overlap
    exact 31-date sidecar
    valid realization chronology
    no non-null targets when realization is absent
    all 15 coordinate x horizon calibration cells have actual non-null evidence
    producer row/source-presence counts reconcile

It writes only a compact TWO_FILE_LOGICAL_UNION_NO_COPY manifest.

No panel concatenation.
No old panel rebuild.
No sidecar rebuild.
No producer rerun.
No historical Forecast replay.
No workflow/current mutation.

Success:
    V1332_PLUS_V1383_LOGICAL_COMBINED_CALIBRATION_PANEL_READY

Next:
    BIND_V1333_CALIBRATION_PRODUCER_TO_LOGICAL_COMBINED_PANEL
