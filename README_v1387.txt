SignalForge Forecast logical combined calibration panel validation
v1.0.387

Prerequisite
------------
v1386:
    V1332_STREAMING_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_READY
    sidecar_status = COMPLETE_ACCEPTED

Purpose
-------
Validate the accepted old v1332 calibration panel plus the accepted v1383
31-date sidecar as ONE logical calibration panel.

This does NOT create a concatenated ~1 GiB replacement file.

Method
------
Stream-scan both existing files read-only and prove:

1. exact schema parity
2. old panel decision dates remain inside old v1256 authority
3. sidecar dates equal exact 31-date v1358-v1256 set difference
4. zero decision-date overlap between base and sidecar
5. zero missing or duplicate (symbol, decision_date, horizon) keys
6. producer-native label availability semantics on both files:
       label available =
           target_row_present == True
           AND target_realization_date != null
7. available labels carry all three physical targets
8. available realization chronology is valid
9. unavailable labels carry no non-null physical targets
10. producer evidence counts reconcile to physical rows
11. both input files are unchanged after validation

Output
------
A compact logical manifest containing the two immutable component paths/hashes
and the read contract:

    stream old v1332 panel
    then stream v1383 sidecar
    treat as one schema-identical calibration panel

No combined materialization.
No full v1332 rebuild.
No producer rerun.
No historical Forecast replay.
No workflow/current mutation.

Success:
    V1332_PLUS_V1383_LOGICAL_COMBINED_CALIBRATION_PANEL_READY

Next:
    BIND_V1333_CALIBRATION_PRODUCER_TO_LOGICAL_COMBINED_PANEL
