SignalForge bounded candidate-generator core workflow closure
v1.0.435

Prerequisites
-------------
v1433:
    CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_DOCUMENTED_COMPLETE_ACCEPTED

v1434:
    FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_INSTALLED_SYNTHETICALLY_VALIDATED_ACCEPTED

Purpose
-------
Close and document the prospective bounded candidate-generator core before
binding it to the frozen v1.5.46 validators or using current-date contracts.

Accepted prospective core
-------------------------
    src/signalforge/engines/construction/
    bounded_candidate_generator.py

Required live import validation:
    validate_core_contract() -> zero blockers

Accepted synthetic evidence
---------------------------
    live data used:                  false
    raw synthetic contracts:         210
    candidate count:                 512
    operator coverage:               16 / 16
    candidates per operator:         32
    grammar violations:              0
    duplicate candidate keys:        0
    round-robin first-round coverage:true
    selected synthetic expiries:     [4,8,22,50,70]
    ordered expiry pairs:            7
    max strike-pool size:            21

Hard limits remain
------------------
    2 expiry anchors / Forecast horizon
    10 unique expiries / request
    10 ordered expiry pairs / request
    24 strikes / right / expiry
    4 partner strikes / anchor
    64 candidates / operator / request
    512 candidates / request
    98,816 candidates globally

Still unauthorized
------------------
    live current-date candidate generation
    one-request canary
    193-request generation
    Forecast-conditioned economic valuation
    Execution / Fill advance

Still excluded from authority
-----------------------------
    Strategy Family Eligibility
    old Stage04 strategy mapping
    historical expectancy search input
    historical expectancy primary live ranking
    full Cartesian generation
    generate-everything-then-truncate

Workflow governance
-------------------
The existing granular 04a...04k stage sequence is preserved exactly.

v1435 adds a workflow-level generator-core closure checkpoint and hashes the
prospective core into workflow/current.

No source code is changed by v1435.

Success
-------
    FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_DOCUMENTED_COMPLETE_ACCEPTED

Next
----
    BIND_BOUNDED_CANDIDATE_GENERATOR_TO_FROZEN_V1546_VALIDATORS
