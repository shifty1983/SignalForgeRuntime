SignalForge current option chain v1120 schema/binding reconciliation
v1.0.415

Why v1414 blocked
-----------------
v1414 found the likely current chain authority:

    artifacts/current_run/04_current_option_chain/
    signalforge_current_option_chain_20260827_v1120.jsonl

but its generic flat-field option binder could not bind that file.

This is inconsistent with the fact that the file is explicitly the current
2026-08-27 option-chain artifact and prior Stage05 observed 104,940 contracts.

Purpose
-------
Reconcile ONLY the v1120 schema.

v1415:
    loads the exact v1120 JSONL
    recursively discovers nested scalar paths
    finds candidate paths for:
        symbol
        decision date
        expiration
        right
        strike
    profiles those paths across the full chain
    tests bounded combinations against:
        canonical contract ID
        104,940 unique-contract anchor
        zero duplicate contract IDs
        call + put presence
        nonnegative DTE
        193 request-symbol coverage

Locked contract ID:
    f"{symbol}|{expiration}|{right}|{strike:.8f}"

Locked DTE:
    (expiration_date - decision_date).days

Decision date handling
----------------------
Row-level decision date is preferred.

File-scope decision date 2026-08-27 is allowed ONLY if:
    no row-level binding is sufficient
    filename is explicitly date-scoped to 20260827
    sibling current-chain evidence also independently references 2026-08-27

The script reports whether file-scope dating was needed.

It also inventories nested bid/ask/mid/IV/Greek/OI/volume paths for the next
search-dimension profiling gate.

This stage does NOT:
    bind search caps
    enumerate structures
    generate candidates
    authorize the old Stage05 Cartesian path
    mutate the chain
    mutate request envelopes
    mutate workflow/current

Success
-------
    CURRENT_OPTION_CHAIN_V1120_EXACT_CONTRACT_BINDING_RECONCILED_READY

Next
----
    BIND_V1120_CURRENT_OPTION_CONTRACT_UNIVERSE_WITH_EXACT_SCHEMA
