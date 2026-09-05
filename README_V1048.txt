SignalForge 01B3 Native-Contract Acceptance v1.0.48

This package does NOT rerun 01B3.

Reason:
The v1.0.47 validator incorrectly required Historical Asset Behavior output
to preserve two missing raw Market symbol/date rows.

The native historical_behavior_row_normalizer contract instead materializes
one behavior row for every research symbol on every accepted decision date.

Current native summary:
  Market source rows      254,179
  Asset Behavior rows     254,181
  symbols                 193
  decision dates          1,317
  Regime rows             64
  Option rows             0
  is_ready                true
  blockers                0

254,181 = 193 * 1,317

The +2 rows are therefore the normalizer's complete behavior-grid semantics,
not a data-source mutation.

v1.0.48 validates the already-written physical output and, only if green,
updates:
  workflow/current/workflow_contract.json
  workflow/current/workflow_ledger.md
  artifacts/current_run/workflow_manifest.json

Next gate on success:
  RUN_01C_HISTORICAL_OPTION_STATE
