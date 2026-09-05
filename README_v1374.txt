SignalForge Forecast v1332 producer/storage schema binding
v1.0.374

Purpose
-------
v1373 proved the old v1332 calibration panel is ~0.979 GiB and monolithic/few-file,
not date-partitioned.

This gate binds only:
  - exact v1332 files and sizes
  - monolithic data file candidate
  - bounded schema sample
  - date-key candidates
  - likely join-key candidates
  - producer references under tools/workflow/forecasting
  - metadata path references

Goal
----
Determine whether the corrected 31-date scope can be materialized as a small
additive sidecar and consumed with the frozen old panel, avoiding a second full
~1 GiB copy.

This gate does NOT:
  - rebuild v1332
  - append to or mutate the old v1332 data file
  - interpret stale v1334 results
  - replay Forecast history
  - mutate workflow/current

If one exact producer and usable date/join schema are bound:
  next gate = bind producer join logic + build 31-date additive sidecar.

If multiple producer candidates remain:
  next gate = narrow exact producer/join binding only.
