SignalForge Forecast v1333 date-ordered two-file stream adapter build recovery
v1.0.392

v1391 failure
-------------
v1391 failed at module import with:

    NameError: name 'r' is not defined

The embedded HELPER_SOURCE string was broken by the package-generation quoting.
The build logic did not execute.
No ephemeral adapter was created by v1391.
No calibration ran.
No model fitting occurred.
No frozen source or panel was mutated.

v1392 correction
----------------
Only the packaging/string-literal defect is corrected.

The accepted v1390 design remains unchanged:
    DATE_ORDERED_TWO_FILE_MERGE
    not base->sidecar concatenation

The built ephemeral derivative:
    points v1333 evidence_path to synthetic accepted compatibility evidence
    points panel_path, through that evidence, to the v1388 logical manifest
    replaces only panel_path.open(...) with open_logical_panel_stream(panel_path)
    redirects future calibration output to a fresh v1393 artifact root

The logical stream:
    verifies component hashes
    verifies per-component monotonicity
    rejects cross-component decision-date overlap
    merges the two JSONL streams by decision_date
    yields original JSONL lines to the unchanged v1333 processing body

Statistical logic remains unchanged:
    release_before()
    refresh_models()
    pending-label heap
    feature extraction
    target realization handling
    expanding ridge
    zero-change baseline
    OOS metrics

This package BUILDS and statically validates the adapter only.
It does not run calibration.

Success:
    V1333_EPHEMERAL_DATE_ORDERED_TWO_FILE_STREAM_ADAPTER_READY

Next:
    RUN_V1333_LOGICAL_TWO_FILE_EXPANDING_WALK_FORWARD_CALIBRATION
