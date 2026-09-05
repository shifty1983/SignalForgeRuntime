SignalForge v1120 contract-count semantics attribution
v1.0.416

Prerequisite
------------
v1415 blocked only because:

    exact_v1120_binding_count_not_1:0

Observed facts:
    v1120 raw JSONL rows = 168,416
    prior Stage05 contract count = 104,940

Potential issue
---------------
v1415 required BOTH:
    unique canonical contract IDs = 104,940
    duplicate canonical contract IDs = 0

That may be too strict if v1120 intentionally contains repeated physical rows
per canonical option contract and Stage05 counted a deduplicated contract
universe.

v1416 does NOT change that rule yet.

It attributes:
1. all 32 v1415 binding results
2. how many produce exactly 104,940 UNIQUE canonical contract IDs
3. how many produce 168,416 raw rows / 104,940 unique IDs / 63,476 duplicate
   excess rows exactly
4. whether alias fields are row-wise equivalent:
       symbol vs underlying_symbol
       decision_date vs observation_date vs quote_date
       expiration vs expiration_date
       option_type vs right
5. immediate Stage05/v1073 source contexts around:
       contract_count
       unique_contract
       contract_id
       dedupe / duplicate / set(...)
       104,940
       168,416
6. already-collected Stage05 evidence JSON occurrences of:
       168,416
       104,940
       63,476

This stage is diagnostic only.

It does NOT:
    clear the duplicate requirement
    promote a binding authority
    bind search caps
    enumerate structures
    generate candidates
    authorize the old Cartesian Stage05 path
    mutate workflow/current

Success
-------
    V1120_CONTRACT_COUNT_AND_DUPLICATE_SEMANTICS_ATTRIBUTED

Next
----
    INTERPRET_V1120_RAW_ROW_VS_UNIQUE_CONTRACT_SEMANTICS
