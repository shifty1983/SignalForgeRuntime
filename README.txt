SignalForge Forecast workflow/current scope-field binding
v1.0.366

Safe to run while v1363 is materializing.

Purpose
-------
v1365 established the high-level reference state:

    v1314 physical target authority already referenced everywhere
    v1220/v1256/v1329 artifact paths are not active workflow references
    stale 1282 and 2026-07-10 metadata remains
    corrected v1358 authority is not yet wired as current
    v1268 canonical materialization root is not yet wired as current
    2026-08-21 current required-date terminal is absent

v1366 goes one level deeper without modifying anything.

For JSON workflow authorities it outputs exact RFC-6901-style JSON pointers for
every scalar containing:

    1282
    1313
    2026-07-10
    2026-08-21
    2026-08-27
    historical
    materialization
    forecast
    v148
    v1314
    v1358
    v1268

For README.md and DECISIONS.md it outputs matching line numbers and ±2-line
context.

It separately prints likely stale active-scope JSON fields containing 1282 or
July 10, and existing corrected/current-scope fields containing 1313, Aug 21,
or Aug 27.

This lets the post-v1364 reclosure patch be schema-bound rather than doing
blind text replacement.

No workflow/current mutation.
No canonical mutation.

Success
-------
FORECAST_WORKFLOW_CURRENT_SCOPE_FIELDS_BOUND_FOR_ATOMIC_RECLOSURE

Next
----
After v1363 completes and v1364 validates:

    BUILD_SCHEMA_BOUND_ATOMIC_WORKFLOW_RECLOSURE

The reclosure will preserve legitimate historical provenance such as:
    old 1,282-date prior scope
    July-10 frozen canary/control anchor

while changing only the active/current historical-materialization authority
to the accepted 1,313-date / Aug-21 corrected scope.
