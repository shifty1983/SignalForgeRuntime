SignalForge Forecast v1333 date-ordered two-file stream adapter build
v1.0.391

Prerequisite
------------
v1390:
    V1333_EXACT_TWO_FILE_DATE_ORDERED_STREAM_ADAPTER_PATCH_POINTS_BOUND

Purpose
-------
Build, but DO NOT execute, an ephemeral derivative of the frozen v1333
expanding walk-forward calibrator.

Why date-ordered merge is required
----------------------------------
The logical sidecar contains:
    2022-01-20
and post-2026-07-10 dates through:
    2026-08-21

The base panel ends:
    2026-07-10

Therefore simple base->sidecar concatenation would violate v1333's existing
monotonic decision-date guard.

Adapter design
--------------
v1391 preserves v1333's complete row-processing loop body.

The only physical input change is:

    with panel_path.open(...) as fh:

becomes:

    with open_logical_panel_stream(panel_path) as fh:

where panel_path points to the accepted v1388 logical manifest.

The runtime stream:
    verifies both immutable component SHA-256 hashes
    opens both JSONLs read-only
    enforces monotonicity inside each component
    rejects cross-component decision-date overlap
    merges rows by decision_date
    yields the original JSONL text line to v1333

Existing v1333 semantics remain untouched:
    decision-date monotonic guard
    release_before()
    refresh_models()
    pending-label heap
    target realization chronology
    feature extraction
    15 coordinate x horizon cells
    expanding ridge
    zero-change baseline
    OOS metric accumulation

Evidence compatibility
----------------------
v1333's existing evidence/SHA gates are preserved rather than bypassed.

v1391 creates a synthetic accepted v1332-compatible evidence file whose
"calibration_panel" is the immutable logical manifest and whose SHA is the
manifest SHA.

The derivative's out_dir is also redirected to a fresh future calibration root
so stale v1333 outputs cannot be overwritten.

No calibration execution.
No model fitting.
No frozen v1333 mutation.
No panel mutation.
No workflow/current mutation.

Success:
    V1333_EPHEMERAL_DATE_ORDERED_TWO_FILE_STREAM_ADAPTER_READY

Next:
    RUN_V1333_LOGICAL_TWO_FILE_EXPANDING_WALK_FORWARD_CALIBRATION
