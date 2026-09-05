SignalForge Forecast v1333 logical two-file calibration execution
v1.0.393

Prerequisite
------------
v1392:
    V1333_EPHEMERAL_DATE_ORDERED_TWO_FILE_STREAM_ADAPTER_READY

Purpose
-------
Execute the corrected expanding walk-forward physical Forecast calibration
through the proven date-ordered logical two-file adapter.

This is the calibration MATERIALIZATION gate only.

The run:
    invokes the v1392 ephemeral adapter with --repo
    reads the accepted two-file logical panel by date-ordered merge
    runs the existing frozen v1333 statistical logic
    writes fresh calibration outputs under the v1393 calibration root
    captures stdout/stderr separately
    verifies all immutable inputs remain unchanged

Expected v1333 semantics remain:
    release labels before each prediction date
    target_realization_date chronology
    coordinate-specific / horizon-specific expanding ridge
    zero-change baseline
    OOS metric accumulation

Important governance
--------------------
This stage does NOT accept or interpret the OOS calibration result.

v1333 itself prints:
    OOS calibration preview (NOT acceptance)
    oos_acceptance_decision: NOT_YET_PERFORMED

Therefore success here means only:
    corrected calibration materialized successfully
    all 15 model cells produced OOS evidence
    immutable inputs remained unchanged

OOS acceptance and calibrated-vs-zero interpretation occur in the next gate.

No workflow/current mutation.
No historical Forecast replay.

Success:
    V1333_LOGICAL_TWO_FILE_EXPANDING_WALK_FORWARD_CALIBRATION_MATERIALIZED

Next:
    VALIDATE_AND_INTERPRET_CORRECTED_V1333_OOS_CALIBRATION_EVIDENCE
