SignalForge Forecast corrected physical calibration input preflight
v1.0.373

Purpose
-------
Start the next Forecast sublayer only after v1372 has closed/documented/accepted
historical v1.4.8 materialization.

This preflight is intentionally narrow.

It binds:
    v1372 accepted historical-materialization reclosure
    v1358 corrected 1,313-date authority
    v1268 canonical historical Forecast materialization
    v1314 accepted physical target authority
    stale v1332 calibration-panel artifact
    stale v1333 calibration artifact
    stale v1334 OOS artifact

Primary question
----------------
Can the old v1332 1,282-date calibration panel be reused and extended only for
the 31 corrected required dates?

The script inventories the storage layout without creating another ~1 GB panel.

It does NOT:
    rebuild Forecast history
    rebuild the full v1332 panel
    interpret old v1334 0/15
    mutate workflow/current
    mutate canonical artifacts

If v1332 proves date-partitioned/date-named at the old 1,282-date scope:
    next gate = bounded 31-date calibration-panel extension

Otherwise:
    next gate = narrow producer/schema binding before any materialization
