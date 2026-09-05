SignalForge Forecast v1332 exact scope/output binding
v1.0.376

Purpose
-------
v1375 closed the exact producer, join contract, and chronology field contract.

Before creating the 31-date additive calibration sidecar, v1376 binds the
remaining producer-native mechanics:

  - exact decision-date scope logic
  - Forecast input binding
  - physical-target input binding
  - output path construction
  - JSONL write path
  - stale 2026-07-10 / 1282 literals if present
  - exact source context needed for an ephemeral derivative

The producer is frozen by SHA:
  db07cfb3518ec5ab766c66c50eba9dd0ad92833f213a6fecc909fc7625a7dd3d

No producer source mutation.
No old-panel mutation.
No full v1332 rebuild.
No Forecast replay.
No workflow/current mutation.

Success next gate:
  CREATE_EPHEMERAL_V1332_31_DATE_SIDECAR_DERIVATIVE_FROM_BOUND_SCOPE_AND_OUTPUT
