SignalForge Stage05 104,940 reduction predicate reconciliation
v1.0.418

v1417 proved that the v1073 chain adapter does not perform the reduction.

Its per-symbol consumer returns the full accepted chain shard and reports:
    merged_row_count    = len(_merged)
    canonical_row_count = len(_merged)
    chain_row_count     = len(_merged)
    contract_count      = len(_merged)

The accepted shard manifest remains:
    168,416 rows
    193 symbols

Yet Stage05 preflight reports:
    adapted_option_contract_count = 104,940

Therefore 168,416 -> 104,940 occurs downstream of the chain adapter.

Purpose
-------
Locate the exact Stage05 preflight/Construction code that owns the reduction.

v1418 inspects only immediate Stage05 preflight sources in:
    tools/workflow/construction

and the existing:
    artifacts/current_run/05_construction/preflight/
    construction_preflight_summary.json

It reports:
    adapted_option_contract_count source contexts
    valid-contract source contexts
    the owning function(s)
    contract-quality terms around the reducer
    strategy-authority terms around the reducer
    contract/filter/adaptation fields in the existing preflight summary

This remains diagnostic.

It does NOT:
    declare the 104,940 predicate reusable
    force raw v1120 to 104,940
    relax duplicate semantics
    promote a contract universe
    choose search caps
    enumerate structures
    generate candidates
    mutate workflow/current

Success:
    STAGE05_104940_REDUCTION_OWNER_AND_PREDICATE_CONTEXT_RECONCILED

Next:
    REPRODUCE_AND_CLASSIFY_STAGE05_104940_REDUCTION_PREDICATE
