SignalForge Forecast v1332 sidecar conditional chronology reconciliation
v1.0.384

Observed v1383 result
---------------------
The 31-date sidecar was successfully materialized:

    rows:             29,915
    decision dates:   31
    symbols:          193
    horizons:         5 / 10 / 20 / 40 / 60
    join-key missing: 0
    duplicates:       0
    producer ready:   True
    producer blockers:0

v1383 was blocked only because its post-validator required
target_realization_date on every row.

That is stricter than the v1332 producer contract.

Producer-native row schema includes:
    target_row_present

Correct rule:
    target_row_present == True
        target_realization_date must exist
        target_realization_date > decision_date
        targets mapping must exist

    target_row_present == False
        target_realization_date may be null
        this is an explicit missing/right-censored physical label,
        not a chronology violation

v1384 does not rerun or mutate the sidecar.
It only validates the existing v1383 sidecar under the producer-native
conditional chronology contract and reconciles its counts against the
v1383 producer evidence.

No semantic change to v1332.
No sidecar rebuild.
No producer rerun.
No Forecast replay.
No workflow/current mutation.

Success:
    V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY

Next:
    VALIDATE_LOGICAL_COMBINED_V1332_PLUS_V1383_CALIBRATION_PANEL
