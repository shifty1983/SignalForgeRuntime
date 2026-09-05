SignalForge bind current option-contract universe
v1.0.414

Prerequisite
------------
v1413:
    CONSTRUCTION_SEARCH_193_REQUEST_ENVELOPES_MATERIALIZED_ACCEPTED

Purpose
-------
Bind the actual current 2026-08-27 option-contract authority to the 193
Construction/Search request envelopes without enumerating structures.

v1414 uses the prior Stage 05 v1073 observation:

    current contract count = 104,940

only as a lineage/reconciliation anchor to locate the exact contract source
that the prior Construction preflight consumed.

The old Stage 05 Cartesian structure workflow remains unauthorized.

Discovery is narrow:
    tools/workflow/construction
    artifacts/current_run
    shallow Stage05/construction-preflight evidence under artifacts

Candidate acceptance requires a UNIQUE referenced data source that:
    is option-contract shaped
    has 2026-08-27 rows
    binds symbol / decision_date / expiration / right / strike
    has zero duplicate canonical contract IDs
    matches the prior 104,940-contract Stage05 anchor
    contains calls and puts
    contains no expired contracts

Locked contract ID:
    f"{symbol}|{expiration}|{right}|{strike:.8f}"

Locked DTE:
    (expiration_date - decision_date).days

The gate also profiles:
    contract symbol count
    request-symbol coverage
    missing request symbols
    extra symbols
    expiration count
    call/put counts
    DTE min / median / max
    bid/ask/mid/IV/Greeks/OI/volume availability

This stage does NOT:
    materialize per-request contract lists
    choose numeric search caps
    enumerate structures
    generate candidates
    mutate the 193 request envelopes
    mutate workflow/current

Success
-------
    CURRENT_OPTION_CONTRACT_UNIVERSE_BOUND_TO_193_CONSTRUCTION_SEARCH_REQUESTS_ACCEPTED

Next
----
    PROFILE_OPTION_UNIVERSE_BY_193_REQUESTS_AND_BIND_SEARCH_DIMENSION_CAPS
