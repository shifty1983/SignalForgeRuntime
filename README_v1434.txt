SignalForge Forecast-conditioned bounded candidate-generator core
v1.0.434

Prerequisite
------------
v1433:
    CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_DOCUMENTED_COMPLETE_ACCEPTED

Purpose
-------
Build the prospective CORE candidate generator before any live Construction
enumeration.

Prospective source on success:
    src/signalforge/engines/construction/bounded_candidate_generator.py

The core consumes:
    accepted Construction-native topology registry
    accepted hard search-cap policy
    normalized option contracts
    exact five-horizon Forecast bundle

It implements:
    canonical contract normalization
    exact 5/10/20/40/60 Forecast bundle handling
    max 10 expiry anchors/request
    max 10 ordered multi-time expiry pairs
    max 24 strikes/right/expiry
    ATM + Forecast-move-unit + absolute-delta strike coverage
    max 4 partner strikes/anchor
    all 16 accepted topology operators
    lazy round-robin topology scheduling
    max 64/operator/request
    max 512/request
    global GenerationBudget max 98,816
    candidate grammar self-validation

Synthetic validation only
-------------------------
v1434 does NOT read the live 168,416-contract universe.

It generates a small synthetic option chain and Forecast bundle only to prove:
    all 16 operators can emit
    first round covers all 16 operators
    operator caps are respected
    request cap is respected
    expiry/strike pool caps are respected
    candidate keys are unique
    topology grammars are valid
    no economic score is assigned
    no historical expectancy score is assigned

This is core self-validation, not live candidate generation.

Still not authorized
--------------------
    live one-request generation
    193-request generation
    existing v1.5.46 validator binding
    Forecast-conditioned economic valuation
    workflow/current closure
    Execution/Fill advance

No Strategy Family Eligibility, old Stage04 strategy mapping, historical
expectancy search input, full Cartesian generation, or generate-then-truncate
behavior is used.

Success
-------
    FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_INSTALLED_SYNTHETICALLY_VALIDATED_ACCEPTED

Next
----
    DOCUMENT_BOUNDED_CANDIDATE_GENERATOR_CORE_COMPLETE_ACCEPTED
