SignalForge diagonal distinct-strike frozen-grammar reconciliation
v1.0.438

v1437 proved a narrow semantic mismatch:
    512 candidates
    496 valid
    16 invalid
    0 exceptions

Only:
    call_diagonal: 8 invalid
    put_diagonal:  8 invalid

All sampled failures were same-strike near/back diagonals.
All other 14 operators had 100% frozen parity.

v1438 corrects only this semantic claim:

    prior:
    TWO_DISTINCT_OR_EQUAL_STRIKES_ALLOWED_BY_OPERATOR

    corrected:
    TWO_DISTINCT_STRIKES_REQUIRED

The prospective topology registry and bounded candidate generator are patched.
The frozen v1.5.46 engine and frozen validator adapter are not modified.

After patching, the entire 512-candidate synthetic stream is rerun through:
    frozen _validated()
    frozen iter_family_candidates()
    exact leg-multiset matching

Required acceptance:
    512 / 512 valid
    0 invalid
    0 exceptions
    16 / 16 operators full parity
    0 generated equal-strike diagonals

If parity fails, the two prospective source files are rolled back and
workflow/current is not advanced.

If parity passes, v1438 documents the correction in workflow/current,
preserves every granular 04-stage record/status, and authorizes only the next
one-request current-date canary.

The 193-request run, valuation, Construction closure, and Execution/Fill remain
unauthorized.

Success:
    DIAGONAL_DISTINCT_STRIKE_FROZEN_GRAMMAR_RECONCILED_DOCUMENTED_COMPLETE_ACCEPTED

Next:
    RUN_ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY
