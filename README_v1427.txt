SignalForge Construction/Search hard search-cap policy workflow closure
v1.0.427

Prerequisites
-------------
v1425:
    CONSTRUCTION_SEARCH_REBUILD_FOUNDATION_DOCUMENTED_COMPLETE_ACCEPTED

v1426:
    PRESPECIFIED_FORECAST_CONDITIONED_HARD_SEARCH_CAP_POLICY_LOCKED_ACCEPTED

Purpose
-------
Document and close the hard numeric search-cap policy sublayer before
advancing to topology/operator definition.

This follows the corrected workflow model from v1425:
    Construction is represented by granular 04a...04k stage records.
    No single existing stage is repurposed as "overall Construction."

v1427 therefore:
    preserves stages[] exactly
    preserves every existing stage status exactly
    adds a workflow-level hard-cap closure checkpoint
    adds a dedicated closure document
    keeps overall Construction/Search rebuild ACTIVE_UPDATE

Accepted hard caps
------------------
    expiry anchors / Forecast horizon       2
    unique expiries / request              10
    ordered multi-time expiry pairs        10
    strikes / right / expiry               24
    partner strikes / anchor                4
    leg references / request               480
    candidates / operator / request         64
    candidates / request                   512
    global candidates                    98,816

Required anti-explosion behavior
--------------------------------
    lazy or streaming generation
    stop when budget exhausted

Forbidden
---------
    full Cartesian materialization
    all strike-pair enumeration
    all expiry-pair enumeration
    generate-everything-then-truncate

Still not authorized
--------------------
    topology/operator registry finalization
    structure enumeration
    candidate generation
    forecast-conditioned candidate valuation
    advance to Execution/Fill
    Strategy Family Eligibility
    historical expectancy as primary live ranker/filter

Workflow mutation
-----------------
Updates the six workflow/current authorities plus:

    workflow/current/
    CONSTRUCTION_SEARCH_HARD_CAP_POLICY_CLOSURE.md

Promotion is staged, validated, lock-bound, and rollback-capable.
The live stages[] array is semantically preserved exactly.

Success
-------
    CONSTRUCTION_SEARCH_HARD_CAP_POLICY_DOCUMENTED_COMPLETE_ACCEPTED

Next
----
    DEFINE_CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_AND_BUDGET_BINDING
