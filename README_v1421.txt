SignalForge bind full v1120 option-contract universe to 193 requests
v1.0.421

Prerequisite
------------
v1420:
    STAGE05_104940_COUNT_EXACTLY_ATTRIBUTED_TO_36_SYMBOL_STAGE04_SUBSET

v1420 proves:
    v1120 = 168,416 unique contracts / 193 symbols
    old Stage04 = 36 symbols
    contracts on old 36 symbols = 104,940
    contracts on other 157 symbols = 63,476
    Stage05 adapter rejected rows = 0

Therefore 104,940 is retired as a current-universe target.
It is the population induced by the obsolete Stage04 symbol restriction.

Purpose
-------
Bind the FULL v1120 2026-08-27 chain to the new 193
Forecast+Opportunity Construction/Search requests.

v1421 proves:
    168,416 source rows
    168,416 unique canonical contract IDs
    zero duplicate contract IDs
    zero invalid contract rows
    193 chain symbols
    exact equality with the 193 request symbols
    every request symbol has option contracts
    nonnegative DTE

Locked contract ID:
    f"{symbol}|{expiration}|{right}|{strike:.8f}"

Locked DTE:
    (expiration_date - decision_date).days

The binding uses producer-native first-nonnull aliases and records exactly
which physical field supplied symbol/date/expiration/right/strike across the
chain.

Lightweight per-request binding
-------------------------------
v1421 creates only 193 binding rows.

Each contains:
    request_id
    symbol
    contract_count
    hash of that symbol's canonical contract-ID set
    expiration count
    call/put counts
    DTE min/median/max
    full-chain source path/hash

It does NOT copy or materialize 168,416 contracts into request files.

Governance
----------
    old 104,940 population = retired
    old Stage04 symbol restriction = unauthorized
    Strategy Family Eligibility = false
    historical expectancy primary live ranker = false
    full Cartesian materialization = false

This stage does NOT:
    choose search dimensions
    choose search caps
    enumerate structures
    generate candidates
    mutate workflow/current

Success
-------
    FULL_V1120_168416_CONTRACT_UNIVERSE_BOUND_TO_193_REQUESTS_ACCEPTED

Next
----
    PROFILE_FULL_V1120_UNIVERSE_AND_BIND_FORECAST_CONDITIONED_SEARCH_DIMENSIONS
