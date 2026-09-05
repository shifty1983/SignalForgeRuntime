SignalForge Construction-native topology operator registry
v1.0.432

Repair scope
------------
v1430 wrote a malformed generated Python registry using JSON boolean literals.

v1431 was intended to repair only that exact partial artifact, but its own
version-bump accidentally changed the repair guard to look for a malformed
v1.0.431 registry instead of the actual malformed v1.0.430 registry.

v1432 fixes only that guard.

Required repair signature:
    REGISTRY_VERSION = "1.0.430"
    Generated and validated by v1.0.430.
    JSON literal "bounded_risk": true
    OPERATORS present
    validate_registry() present

If the existing file does not match that signature, v1432 refuses overwrite.

Before repair, v1432 records the exact SHA-256 of the existing partial core
file. It then renders native Python literals, atomically replaces only that
known malformed file, imports the repaired module, and runs registry
self-validation.

Expected semantic result remains unchanged:
    20 runtime-registered source families
    16 bounded Construction-native operators
    4 unbounded exclusions
    0 unknown families
    4 multi-time calendar/diagonal operators
    12 same-time operators

Budgets remain:
    64 candidates/operator/request
    512 candidates/request
    98,816 global candidates

Still not performed:
    structure enumeration
    candidate generation
    valuation
    workflow/current mutation

Success:
    CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_INSTALLED_VALIDATED_ACCEPTED

Next:
    DOCUMENT_CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_COMPLETE_ACCEPTED
