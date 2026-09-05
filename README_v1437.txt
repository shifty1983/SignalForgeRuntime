SignalForge exact frozen v1.5.46 validator adapter + synthetic parity
v1.0.437

Prerequisites
-------------
v1435:
    FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_DOCUMENTED_COMPLETE_ACCEPTED

v1436:
    FROZEN_V1546_VALIDATOR_SURFACE_ATTRIBUTED_READY_FOR_EXACT_GENERATOR_BINDING

Exact frozen contract
---------------------
The frozen v1.5.46 surface has two distinct responsibilities:

1. StreamingRuleCompliantConstructionEngine._validated
   Validates:
       symbol
       OptionContract shape
       call/put right
       positive strike policy
       unique contract IDs
       allowed family IDs

2. StreamingRuleCompliantConstructionEngine.iter_family_candidates
   Runs the exact frozen v1.5.22/v1.5.25 family generator.

Therefore v1437 does not invent a validator.

It installs:

    src/signalforge/engines/construction/
    frozen_v1546_validator_adapter.py

For each prospective candidate the adapter:
    builds a leg-only frozen OptionContract universe
    constructs bounded ConstructionPolicy for that exact family
    explicitly invokes frozen _validated()
    invokes frozen iter_family_candidates()
    compares canonical leg multisets
    accepts only if the frozen family generator emits the exact structure

This is stronger than checking the new generator's own grammar because the
frozen family generator is used as the semantic oracle.

Synthetic parity only
---------------------
v1437 recreates the exact v1434 synthetic fixture and 512 candidate stream.

No live 168,416-contract current universe is read.

Expected successful result:
    512 / 512 frozen grammar matches
    16 / 16 operators full parity
    512 frozen input-validator invocations
    512 frozen family-generator invocations
    zero exceptions

Important:
If parity does not reach 100%, v1437 intentionally blocks.

It reports:
    mismatch count by operator
    validation reason counts
    up to five exact mismatch samples per operator

No mismatch is auto-fixed in this gate.

This is expected to detect subtle frozen-grammar differences such as:
    diagonals requiring different near/back strikes
    butterflies requiring equal wings

Governance
----------
Still not authorized:
    live current-date generation
    193-request generation
    Forecast-conditioned valuation
    Execution/Fill
    workflow/current mutation

Still excluded:
    Strategy Family Eligibility
    historical expectancy
    Opportunity gating
    Execution filtering
    Portfolio filtering
    full Cartesian materialization

Success
-------
    EXACT_V1546_VALIDATOR_ADAPTER_INSTALLED_SYNTHETIC_PARITY_ACCEPTED

Next on success
---------------
    DOCUMENT_FROZEN_V1546_VALIDATOR_BINDING_COMPLETE_ACCEPTED

Next on semantic mismatch
-------------------------
    RECONCILE_ONLY_SYNTHETIC_FROZEN_GRAMMAR_MISMATCHES
