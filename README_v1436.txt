SignalForge frozen v1.5.46 validator-surface reconciliation
v1.0.436

Prerequisite
------------
v1435:
    FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_DOCUMENTED_COMPLETE_ACCEPTED

Purpose
-------
Attribute the exact frozen v1.5.46 validation surface before writing any
adapter between the new prospective bounded generator and the existing
validators.

Why this gate is read-only
--------------------------
The current generator emits a new neutral Construction-native candidate
contract. The frozen v1.5.46 engine may validate structures through methods,
imported functions, helper classes, or generator-bound validation.

Guessing that interface would recreate the kind of drift we are removing.

v1436 therefore discovers first, binds next.

What v1436 inspects
-------------------
Runtime:
    StreamingRuleCompliantConstructionEngine
    family_execution_order()
    all callable engine attributes
    callable signatures
    validator/generator-named callables
    source file + source line when inspectable

Static Construction package:
    every Python file under
    src/signalforge/engines/construction/
    functions/classes with validation/generation semantics
    interesting call sites
    imports
    literal source provenance for all 16 accepted operators

Required to pass
----------------
    all 16 accepted operators still present in frozen runtime family order
    source provenance for all 16 operators
    at least one concrete validator surface discovered
    prospective generator and topology registry still self-validating

This gate does NOT:
    invoke a guessed validator
    install a validator adapter
    use the live 168,416-contract universe
    generate live candidates
    mutate source
    mutate workflow/current

Success
-------
    FROZEN_V1546_VALIDATOR_SURFACE_ATTRIBUTED_READY_FOR_EXACT_GENERATOR_BINDING

Next
----
    INSTALL_EXACT_V1546_VALIDATOR_ADAPTER_AND_RUN_SYNTHETIC_PARITY
