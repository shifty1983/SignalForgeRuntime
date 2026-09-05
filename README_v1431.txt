SignalForge Construction-native topology operator registry
v1.0.431


Repair scope
------------
The previous run reached prospective core source creation, then failed while
importing the generated file because operator dictionaries were serialized
with JSON syntax:

    true / false / null

inside Python source, where the valid literals are:

    True / False / None

Therefore the previous run DID partially mutate:

    src/signalforge/engines/construction/search_topology_registry.py

v1431 handles that partial state explicitly.

It will overwrite an existing registry only when it has the exact known
malformed-v1430 signature:
    REGISTRY_VERSION = "1.0.430"
    JSON boolean literal present
    generated-v1430 marker
    registry validation function present

Any other preexisting content blocks rather than being overwritten.

The repaired registry uses pprint.pformat() to emit native Python literals,
then imports and executes validate_registry() before acceptance.

No workflow/current mutation and no candidate generation occur.

Prerequisite
------------
v1427:
    CONSTRUCTION_SEARCH_HARD_CAP_POLICY_DOCUMENTED_COMPLETE_ACCEPTED

Purpose
-------
Create the prospective CORE topology/operator registry for the replacement
Construction/Search path before any candidate is generated.

This follows the anti-drift rule:

    BUILD PROSPECTIVE CORE ENGINE FIRST
        ->
    historical replay calls core
        ->
    paper runtime calls core

Repair scope
------------
v1429 successfully loaded the engine through its package namespace and
returned the live 20-family `family_execution_order()`.

It then blocked on a provenance assertion that required each family ID to
appear literally inside `streaming_construction_v1546.py`. That assertion is
invalid for families supplied through imported registries/constants.

v1431 changes only provenance semantics:

    authoritative membership
        = runtime family_execution_order()

    literal occurrence in streaming_construction_v1546.py
        = diagnostic only

    literal occurrence anywhere under
    src/signalforge/engines/construction/
        = additional diagnostic provenance only

Absence of a literal string is not a blocker when the live Construction
engine itself registers the family at runtime.

The already-observed v1429 semantic population remains the expected target:

    20 registered source families
    16 bounded Construction-native operators
    4 unbounded exclusions
    0 unknown families

All topology classification, bounded-risk policy, calendar/diagonal
multi-time semantics, 64/operator/request ceiling, 512/request ceiling,
zero candidate generation, and zero workflow mutation are unchanged.

Prior repair scope
------------------
v1428 blocked before any registry/source mutation because it loaded the
Construction engine as a standalone file. That breaks the engine's package
relative imports such as `.contracts_v1522`.

v1431 changes only the loader:
    import signalforge.engines.construction.streaming_construction_v1546
through the repository's `src` package root.

It verifies the imported module's __file__ exactly matches the expected
v1.5.46 source before continuing.

All operator classification, hard-cap binding, bounded-risk governance,
zero-enumeration behavior, and workflow/current preservation are unchanged.

Source basis
------------
v1431 reads the concrete Construction grammar membership from:

    src/signalforge/engines/construction/
    streaming_construction_v1546.py

specifically:

    StreamingRuleCompliantConstructionEngine.family_execution_order()

It does NOT read or use:
    Stage04 candidate strategy mappings
    Strategy Family Eligibility
    historical expectancy

Each registered bounded-risk concrete grammar is classified as a neutral
Construction-native topology operator.

Any unknown registered family BLOCKS rather than being silently guessed.

Any naked/unbounded-risk source family is explicitly excluded under the
locked bounded-risk Construction policy.

Underlying-dependent structures such as covered calls/collars/protective puts
are not treated as option-only Construction operators in this registry.

Multi-time semantics
--------------------
Calendars and diagonals are locked to:

    FRONT_DTE < BACK_DTE

and retain multi-time settlement semantics.

Budget binding
--------------
Every accepted operator receives the existing HARD CEILING:

    64 candidates / operator / request

This is a ceiling, not a reservation.

The request-global ceiling remains:

    512 candidates / request

Scheduling is bound as:

    round-robin coverage first
        ->
    Forecast-conditioned search priority

Each operator gets its first valid candidate before any operator gets a
second candidate when possible.

No Strategy Family Eligibility or historical expectancy may enter scheduling.

Prospective core source
-----------------------
On success v1431 atomically creates:

    src/signalforge/engines/construction/
    search_topology_registry.py

The generated core module contains:
    finite accepted operator registry
    leg count
    right grammar
    strike relation
    expiry relation
    same-time vs multi-time semantics
    bounded-risk flag
    per-operator candidate ceiling
    registry self-validation

This is a source mutation, but NOT workflow/current mutation.

Still NOT performed
-------------------
    structure enumeration
    candidate generation
    valuation
    historical replay
    paper runtime
    workflow/current closure

Success
-------
    CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_INSTALLED_VALIDATED_ACCEPTED

Next
----
    DOCUMENT_CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_COMPLETE_ACCEPTED
