SignalForge Forecast historical v1.4.8 atomic workflow reclosure
v1.0.372

Prerequisites:
  v1369 completion reconciliation ready
  v1370 write-set preservation ready
  v1371 final historical materialization validation ready

Mutates only workflow/current documentation/authorities.

Updates:
  workflow/current/README.md
  workflow/current/DECISIONS.md
  workflow/current/signalforge_current_workflow.json
  workflow/current/signalforge_current_stage_status.json
  workflow/current/signalforge_current_provenance_manifest.json
  workflow/current/CURRENT_WORKFLOW.lock.json
  workflow/current/FORECAST_HISTORICAL_V148_MATERIALIZATION_CLOSURE.md

The old 1282 / 2026-07-10 materialization state is retained as explicit
SUPERSEDED_PRIOR_SCOPE_PROVENANCE.

Current active materialization state becomes:
  1313 required dates
  last required date 2026-08-21
  physical all-date edge 2026-08-27
  Aug24-Aug27 right-censored
  preservation claim write_set_semantic_preservation
  no byte-for-byte snapshot claim

Forecast overall remains ACTIVE_UPDATE.
Downstream advance remains unauthorized.

The script snapshots all pre-mutation workflow files under its artifact output
and rolls back all workflow mutations automatically if post-write validation fails.

No canonical mutation.
No Forecast source mutation.
No historical replay.

Next gate:
  RESUME_CORRECTED_PHYSICAL_FORECAST_CALIBRATION
