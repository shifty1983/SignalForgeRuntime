SignalForge Stage05 v1073 adapted-contract universe semantics
v1.0.417

v1416 result
-------------
v1120 raw rows:
    168,416

v1120 unique canonical contracts:
    168,416

v1120 duplicate canonical contract IDs:
    0

Prior Stage05 contract count:
    104,940

Therefore 104,940 is NOT:
    raw v1120 row count
    unique v1120 contract count
    deduplicated v1120 contract count

Do NOT relax the duplicate-contract rule.

Purpose
-------
Trace the exact Stage05 v1073 adapter boundary that turns the accepted
168,416-row current chain into the old 104,940 adapted Construction contract
universe.

v1417 reads only:
    install_stage05_chain_adapter_semantics_repair_v1073.py
    existing Stage05/construction evidence JSON
    existing paths referenced by that evidence

It captures:
    every _merged occurrence
    every _valid_contracts occurrence
    the "contract_count": len(_merged) expression
    the 168416 raw-chain guard
    function-level adapter/merge/validation inventory
    quality/filter terms in the _merged semantic window
    strategy-authority terms in that same window
    Stage05 evidence records containing 104,940
    any referenced persisted JSONL with 104,940 or 168,416 rows

Important
---------
This is still an attribution gate.

Even if an old 104,940 adapted universe exists, v1417 does NOT authorize
reusing it until the adapter predicates are proven strategy-neutral under the
new architecture.

It does NOT:
    relax duplicate semantics
    bind v1120 as a 104,940-contract authority
    promote an adapted contract authority
    bind search caps
    enumerate structures
    generate candidates
    authorize the old Cartesian Stage05 path
    mutate workflow/current

Success
-------
    STAGE05_V1073_168416_RAW_TO_104940_ADAPTED_BOUNDARY_ATTRIBUTED

Next
----
    RECONCILE_V1073_ADAPTER_PREDICATES_AND_PERSISTED_104940_UNIVERSE
