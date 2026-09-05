SignalForge Construction/Search rebuild foundation closure
v1.0.425

Why v1423/v1424 were wrong
--------------------------
v1423 assumed workflow/current had one overall Construction stage.

v1424 proved that assumption false. The live workflow uses a granular
Construction sequence with multiple 04* records, including:

    04a_current_option_chain
    04b_structure_search_request
    04d_registry_bounded_topology
    04e_validator_bound_construction
    04g_horizon_repricing_capability
    04j_structure_valuation
    04k_candidate_retention

Therefore choosing one record as "the Construction stage" would corrupt the
workflow model.

Correct closure model
---------------------
v1425 treats the current work as a Construction/Search REBUILD checkpoint.

It:
    preserves every existing stages[] record exactly
    preserves every existing stage status exactly
    adds a top-level rebuild-foundation closure checkpoint
    documents which old stage records are preserved historical evidence but
    are NOT current rebuild authority
    documents the accepted replacement foundation
    keeps overall Construction/Search rebuild ACTIVE_UPDATE

Accepted foundation
-------------------
    193 symbol/date requests
    965 Forecast/Opportunity horizon references
    full v1120 universe:
        168,416 unique contracts
        193 symbols
    old 104,940 / 36-symbol population retired
    Forecast-conditioned search dimensions bound

Still unbound
-------------
    hard numeric search caps
    topology/operator budgets
    per-request candidate budget
    global candidate budget
    structure enumeration
    candidate generation
    forecast-conditioned candidate valuation

Still unauthorized
------------------
    Strategy Family Eligibility
    old Stage04 symbol restriction
    old 104,940 population as current authority
    old Stage05 Cartesian path
    historical expectancy primary live ranking/filtering
    advance to Execution/Fill

Workflow mutation
-----------------
v1425 updates the six workflow/current authorities plus:

    workflow/current/
    CONSTRUCTION_SEARCH_REBUILD_FOUNDATION_CLOSURE.md

Promotion is staged, validated, lock-bound, and rollback-capable.

Crucially:
    workflow/current/signalforge_current_stage_status.json -> stages[]
    is semantically unchanged.

Success
-------
    CONSTRUCTION_SEARCH_REBUILD_FOUNDATION_DOCUMENTED_COMPLETE_ACCEPTED

Next
----
    DECLARE_PRESPECIFIED_HARD_SEARCH_CAP_POLICY_FROM_V1422_DISTRIBUTIONS
