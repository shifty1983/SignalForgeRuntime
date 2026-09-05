SignalForge Forecast v1332 sidecar producer-native label availability reconciliation
v1.0.386

Resolved semantics from v1385
-----------------------------
The frozen v1332 producer defines:

    target_values_for_row = target_rows.get((decision_date, symbol))

This is source-row presence at the decision date.

Separately:

    observed_date, lag_days = realization_date(
        decision_date,
        horizon,
        dates_for_symbol,
    )

The physical label is populated only when BOTH exist:

    target_values_for_row is not None
    AND
    observed_date is not None

Otherwise all three target values are explicitly written as null.

Therefore:

    target_row_present == True

means:
    the decision-date source target row exists

It does NOT mean:
    a future physical realization exists for this horizon.

Observed v1383 sidecar:
    total rows                         29,915
    source target row present         29,895
    source target row absent              20

    label available                   16,578
    future realization unavailable   13,317
    source target row absent              20

The 13,317 unavailable realizations have zero non-null physical targets.
They are primarily longer horizons near the right edge and are valid
right-censored/unavailable labels, not chronology failures.

Correct chronology rule:
    if observed_date exists:
        observed_date > decision_date

Later calibration training must use:
    target_realization_date < prediction_decision_date

v1386 validates the existing v1383 sidecar only.
No sidecar rerun.
No sidecar mutation.
No producer rerun.
No full v1332 rebuild.
No historical Forecast replay.
No workflow/current mutation.

Success:
    V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY

Next:
    VALIDATE_LOGICAL_COMBINED_V1332_PLUS_V1383_CALIBRATION_PANEL
