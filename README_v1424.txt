SignalForge Construction stage-status exact binding reconciliation
v1.0.424

Why v1423 blocked
-----------------
The workflow closure correctly refused to mutate workflow/current because the
live stage-status document contains TWO records whose contents mention
Construction:

    stages[6]
    stages[7]

A contains-"construction" heuristic is therefore unsafe.

Purpose
-------
Resolve the exact live Construction/Search stage path before retrying the
foundation closure.

v1424 is READ ONLY.

It:
    reads only workflow/current authorities
    enumerates the two Construction-matching stage records
    prints their exact scalar metadata
    scores them using current Search/Foundation semantics
    penalizes downstream Execution/Portfolio/Handoff semantics
    penalizes legacy Stage04/Stage05/SFE semantics
    requires a meaningful score + margin before selecting one
    verifies that the failed v1423 did not partially promote its closure

It does NOT:
    mutate workflow/current
    mark any stage accepted
    set search caps
    enumerate structures
    generate candidates

Success
-------
    CONSTRUCTION_STAGE_STATUS_EXACT_PATH_RECONCILED_READY_FOR_V1423_CLOSURE

Next
----
    RERUN_CONSTRUCTION_SEARCH_FOUNDATION_CLOSURE_WITH_EXACT_STAGE_PATH
