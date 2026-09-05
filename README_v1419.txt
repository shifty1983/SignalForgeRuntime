SignalForge Stage05 adapter_contracts producer trace
v1.0.419

What v1418 proved
-----------------
The old preflight reports:
    raw accepted chain = 168,416 contracts
    adapted contracts  = 104,940

But its own adapter contract states:
    dte_filter_used        = false
    expectancy_filter_used = false
    filter_logic_used      = false
    liquidity_filter_used  = false
    opportunity_filter_used = false

Therefore the 63,476 difference is not explained by those declared filters.

Purpose
-------
Trace the exact producer of the variable:

    adapter_contracts

inside:
    run_stage05_construction_preflight_v1073.py

v1419 builds a backward AST dataflow slice from every write to
adapter_contracts, captures the calls feeding those writes, resolves local
definitions and directly imported SignalForge source definitions where
possible, and classifies only that producer slice for:

    strategy authority terms
    filter terms
    contract/capability adaptation terms

This avoids classifying the entire Stage05 main() merely because later
structure enumeration references candidate strategies.

The gate also reasserts the existing option_chain_adapter_contract flags and
checks for preflight numeric maps that sum to 168,416 or 104,940.

This is still diagnostic.

It does NOT:
    run the adapter
    bind the option universe
    authorize the old Stage05 path
    choose search caps
    enumerate structures
    generate candidates
    mutate workflow/current

Success:
    STAGE05_ADAPTER_CONTRACTS_PRODUCER_DATAFLOW_TRACED

Preferred next gate:
    REPLAY_RESOLVED_STAGE05_ADAPTER_ONLY_AND_ATTRIBUTE_63476_NONADAPTED_ROWS
