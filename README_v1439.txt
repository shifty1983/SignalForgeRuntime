SignalForge diagonal distinct-strike frozen-grammar reconciliation
v1.0.439

Repair scope
------------
v1438 failed before source mutation because its registry patch searched for a
JSON-style double-quoted dictionary literal.

The accepted topology registry is Python source generated through pprint and
uses Python quoting, normally single quotes.

v1439 changes only that source-anchor logic:
    match the exact strike_relation key/value independent of quote style
    require exactly two old diagonal semantic assignments
    replace both with TWO_DISTINCT_STRIKES_REQUIRED

No semantic change from the v1438 plan is introduced.

Evidence basis
--------------
v1437 proved:
    512 candidates
    496 valid
    16 invalid
    0 exceptions

Only:
    call_diagonal: 8 invalid
    put_diagonal:  8 invalid

Every sampled failure was same-strike front/back.
All other 14 operators had 100% frozen parity.

Reconciliation
--------------
Prior:
    TWO_DISTINCT_OR_EQUAL_STRIKES_ALLOWED_BY_OPERATOR

Correct:
    TWO_DISTINCT_STRIKES_REQUIRED

The prospective topology registry and bounded candidate generator are patched.
The frozen v1.5.46 engine and frozen validator adapter are not modified.

Acceptance
----------
After patching, the complete 512-candidate synthetic stream must produce:
    512 valid
    0 invalid
    0 exceptions
    512 frozen _validated invocations
    512 frozen iter_family_candidates invocations
    16 / 16 operators full parity
    0 equal-strike diagonals generated

Failure rolls back both prospective source files and does not advance
workflow/current.

Success also documents the correction in workflow/current while preserving
every granular 04-stage record/status exactly.

Still not authorized:
    193-request current-date generation
    Forecast-conditioned valuation
    Construction closure
    Execution/Fill

Next on success:
    RUN_ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY
