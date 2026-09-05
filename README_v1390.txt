SignalForge Forecast v1333 exact two-file stream adapter binding
v1.0.390

Key finding from v1389
----------------------
v1333 accepts one panel path and enforces monotonic decision dates.

The accepted sidecar contains:
    2022-01-20
    plus 30 dates after 2026-07-10 through 2026-08-21.

Therefore:
    stream old panel, then stream sidecar

is NOT valid, because v1333 would see:
    ... 2026-07-10
    then 2022-01-20

and trigger its monotonic-date failure.

Required adapter
----------------
A date-ordered two-file merge is required.

v1390 is read-only and binds the exact v1333 patch points for:
    evidence_path
    panel_path
    panel SHA checks
    panel_path.open(...)
    line iteration / json.loads(...)
    monotonic date guards

The next ephemeral adapter must:
    read both immutable JSONLs
    merge them by decision_date
    preserve within-file row order for equal dates
    emit no duplicate dates/keys
    feed the existing v1333 row-processing body unchanged

It must NOT change:
    release_before()
    refresh_models()
    pending-label heap
    target_realization_date chronology
    feature extraction
    15 coordinate x horizon cells
    ridge fitting
    zero-change baseline
    OOS metrics
    model/fallback logic

No calibration execution.
No model fitting.
No v1333 source mutation.
No workflow/current mutation.

Success:
    V1333_EXACT_TWO_FILE_DATE_ORDERED_STREAM_ADAPTER_PATCH_POINTS_BOUND

Next:
    BUILD_EPHEMERAL_V1333_DATE_ORDERED_TWO_FILE_STREAM_ADAPTER
