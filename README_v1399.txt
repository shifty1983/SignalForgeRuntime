SignalForge Forecast physical calibration workflow closure
v1.0.399

Prerequisite
------------
v1398:
    CURRENT_2026_08_27_PHYSICAL_OUTPUT_SIDECAR_JOIN_AND_SEMANTICS_VALIDATED
    forecast_calibration_sublayer_status = READY_FOR_DOCUMENTED_CLOSURE

Purpose
-------
Perform the required workflow/current documentation and close ONLY the Forecast
physical calibration sublayer.

Accepted calibration result
---------------------------
    calibrated-model cells:       0 / 15
    zero-change fallback cells:  15 / 15

Accepted current-date physical output
-------------------------------------
    decision date:               2026-08-27
    rows:                        965
    symbols:                     193
    horizons:                    5/10/20/40/60
    matched join keys:           965
    missing keys:                0
    extra keys:                  0

The frozen v1.4.8 Forecast remains unchanged.
The physical outputs remain a separate additive sidecar.

Workflow governance
-------------------
v1399 updates these six existing authorities:

    workflow/current/README.md
    workflow/current/DECISIONS.md
    workflow/current/signalforge_current_workflow.json
    workflow/current/signalforge_current_stage_status.json
    workflow/current/signalforge_current_provenance_manifest.json
    workflow/current/CURRENT_WORKFLOW.lock.json

and creates:

    workflow/current/FORECAST_PHYSICAL_CALIBRATION_CLOSURE.md

Safety:
    edits are staged first
    staged edits are validated
    JSON changes are additive top-level closure block only
    preexisting JSON content is verified unchanged
    Markdown changes are append-only marked sections
    originals are backed up under the v1399 artifact
    promotion uses same-directory atomic replace
    any promotion/post-validation failure rolls workflow/current back

This closes ONLY:
    physical_calibration = COMPLETE_ACCEPTED

It explicitly keeps:
    Forecast overall = ACTIVE_UPDATE
    downstream advance authorized = False

Success:
    FORECAST_PHYSICAL_CALIBRATION_SUBLAYER_DOCUMENTED_COMPLETE_ACCEPTED

Next:
    FINAL_FORECAST_LAYER_DOCUMENTED_CLOSURE

Do not advance to Opportunity or Construction before the overall Forecast layer
is explicitly documented and marked COMPLETE_ACCEPTED.
