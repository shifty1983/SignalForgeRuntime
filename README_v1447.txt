SignalForge Opportunity characterization-context scheduler
semantic-predecessor closure v1.0.447

Observed v1446 failure
----------------------
v1446 failed before workflow promotion with:

    unable to resolve accepted v1444 Opportunity scheduler result
    attempts=[]

Cause
-----
The accepted scheduler behavior was produced by v1443:

    OPPORTUNITY_CHARACTERIZATION_CONTEXT_BOUND_TO_BOUNDED_SEARCH_SCHEDULING_ACCEPTED

v1444, v1445, and v1446 are closure attempts. They are not required to exist
as accepted predecessor artifacts.

v1446 incorrectly searched artifacts/current_run only for JSON paths
containing the literal string "v1444".

v1447 repair
------------
v1447 closes the scheduler layer directly from the exact accepted v1443 result:

    artifacts/current_run/
    06_opportunity_context_bounded_search_scheduler_v1443/
    opportunity_context_bounded_search_scheduler_result_v1443.json

It requires:
    is_ready true
    exact accepted v1443 decision
    blocker_count 0
    965 Opportunity rows
    193 Opportunity symbols
    horizons 5/10/20/40/60
    Opportunity role CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY
    scheduler role DETERMINISTIC_TIEBREAK_ONLY
    Opportunity consumed by generator
    no family gate
    no hard-cap mutation
    512 baseline candidates
    512 conditioned candidates
    deterministic conditioned replay
    16/16 operator membership
    positive conditioned coverage for all 16 operators
    per-operator count movement <= 1
    zero duplicate candidate keys
    zero equal-strike diagonals
    512 frozen validation results
    zero validation exceptions
    512 valid
    zero invalid
    frozen parity 1.0
    no Strategy Family Eligibility authority
    no historical expectancy search input
    no old Stage04 strategy mapping
    no full Cartesian materialization
    no 193-request generation
    no Forecast-conditioned valuation
    no Execution/Fill advance

Source hash binding
-------------------
v1447 revalidates the exact v1443 source hashes for:

    src/signalforge/engines/construction/
    opportunity_search_context.py

    src/signalforge/engines/construction/
    bounded_candidate_generator.py

If those current sources do not match the accepted v1443 hashes, closure blocks.

Workflow predecessor
--------------------
The already-closed one-request canary is resolved semantically from
workflow/current by its accepted decision/status rather than by one hard-coded
top-level key.

Partial promotion safety
------------------------
v1447 scans workflow/current for any markers from v1444, v1445, or v1446
closure attempts.

If any partial scheduler-closure promotion is detected, v1447 blocks instead
of stacking a second closure record.

Workflow mutation
-----------------
On success v1447:
    appends README.md
    appends DECISIONS.md
    adds a workflow-level closure record
    writes OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_CLOSURE.md
    updates workflow/provenance/lock JSON
    preserves stages[] exactly
    preserves all existing granular 04-stage statuses exactly

No source code is changed.

Downstream authorization
------------------------
This closure does NOT authorize all 193 requests.

It closes the scheduler binding and advances only to:

    RECONCILE_193_REQUEST_BOUNDED_GENERATION_READINESS_FROM_CLOSED_OPPORTUNITY_CONTEXT_SCHEDULER

Still not authorized:
    193-request generation
    Forecast-conditioned valuation
    Construction final closure
    Execution/Fill

Success
-------
    OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_BINDING_DOCUMENTED_COMPLETE_ACCEPTED
