SignalForge Stage05 104,940 symbol-subset attribution
v1.0.420

Key observation from v1419
--------------------------
Stage05 does not run workers for all 193 current option-chain symbols.

Its jobs are created from:

    by_symbol

which is built from the old Stage04 candidate basis.

v1073 requires:
    Stage04 candidate rows = 360
    Stage04 candidate symbols = 36

Then Stage05 sums:

    result["adapter_summary"]["output_contract_count"]

only across those 36 symbol workers.

This suggests the apparent:

    168,416 -> 104,940

"contract reduction" may actually be:

    168,416 contracts across 193 symbols
        ->
    select old Stage04 36 symbols
        ->
    104,940 full chain contracts on those 36 symbols

Purpose
-------
Prove or disprove that identity exactly.

v1420:
    resolves CANDIDATE_REL from the v1073 source
    loads the exact old Stage04 candidate basis
    proves 360 rows / 36 symbols
    loads the accepted v1120 chain
    proves 168,416 rows / 193 symbols / 168,416 unique contract IDs
    counts v1120 contracts on the old 36 Stage04 symbols
    counts contracts on the other 157 symbols
    compares the old 36-symbol sum to 104,940
    compares all 193 v1120 symbols with the new 193 request envelopes

If existing Stage05 per-symbol result JSON files are present, it additionally
proves:
    36 result files
    adapter output sum = 104,940
    adapter rejected total = 0
    each symbol adapter output equals that symbol's full v1120 chain count

Interpretation
--------------
If exact, then 104,940 is NOT:
    a contract-quality filter
    an adapter rejection population
    a deduplicated chain

It is the contract population after the obsolete Stage04 symbol restriction.

That population must not constrain the new Construction/Search path, because
the new architecture intentionally removed Strategy Family Eligibility and
has 193 Forecast+Opportunity request symbols.

This stage does NOT:
    bind the new contract universe yet
    choose search caps
    enumerate structures
    generate candidates
    mutate workflow/current

Success
-------
    STAGE05_104940_COUNT_EXACTLY_ATTRIBUTED_TO_36_SYMBOL_STAGE04_SUBSET

Next
----
    BIND_FULL_V1120_168416_CONTRACT_UNIVERSE_TO_193_REQUESTS
