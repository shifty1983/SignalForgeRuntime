SignalForge Forecast v1332 target presence / realization semantic binding
v1.0.385

Why
---
v1384 proved that the previous interpretation was still too strong:

    target_row_present == True
    does NOT imply
    target_realization_date is populated

Observed:
    total sidecar rows:                  29,915
    target_row_present == True:          29,895
    target_row_present == False:             20
    True + missing realization:          13,317
    producer chronology violations:           0

Do not invent another chronology rule.

v1385 is read-only. It binds the exact producer semantics for:
    target_values_for_row
    observed_date
    lag_days
    targets
    target_row_present
    target_realization_date
    target_realization_lag_days

It also classifies the existing v1383 sidecar into:
    present_with_realization
    present_without_realization
    absent_without_realization
    absent_with_realization

For each category it reports:
    counts
    counts by horizon
    counts by decision date
    non-null target-value counts
    realization-lag types
    sample rows

The script intentionally does NOT reinterpret the semantics itself.

No sidecar execution.
No sidecar mutation.
No producer rerun.
No workflow/current mutation.

Success next gate:
    INTERPRET_ONLY_BOUND_TARGET_PRESENCE_REALIZATION_SEMANTICS
