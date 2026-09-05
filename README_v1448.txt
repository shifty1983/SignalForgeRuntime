SignalForge 193-request bounded-generation readiness reconciliation
v1.0.448

Prerequisite
------------
v1447:
    OPPORTUNITY_CHARACTERIZATION_CONTEXT_SCHEDULER_BINDING_DOCUMENTED_COMPLETE_ACCEPTED

Purpose
-------
Prove the full 193-request current-date population is structurally ready for
bounded generation WITHOUT actually generating the population.

This is the explicit readiness gate between:
    one-request live canary + Opportunity scheduler closure
and:
    population-wide bounded generation

What v1448 validates
--------------------
Closed predecessors:
    v1447 Opportunity scheduler closure
    v1442 one-request current-date canary closure
    v1439 frozen v1.5.46 validator binding

Request population:
    193 unique symbol/date requests
    decision date 2026-08-27

Full option universe:
    168,416 contracts
    193 symbols
    84,208 calls
    84,208 puts
    exact request-symbol set match
    full spot coverage
    full delta coverage
    full strike / expiration coverage
    every symbol has both calls and puts

Forecast:
    965 current rows
    193 symbols
    exactly 193 rows for each horizon 5/10/20/40/60
    exact request-symbol set match
    exact 193x5 key universe
    expected_absolute_move present for every current Forecast row

Opportunity:
    965 current rows
    193 symbols
    exactly 193 rows for each horizon 5/10/20/40/60
    exact request-symbol set match
    exact 193x5 key universe
    exact Forecast/Opportunity key join
    every row contains non-key characterization context
    role remains CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY

Population bounded-pool preflight
---------------------------------
For all 193 requests v1448 calls ONLY:
    build_bounded_contract_pools()

It does NOT call:
    generate_bounded_candidates()

This proves every request can build its Forecast-conditioned search pools under:
    <= 10 selected expiries
    <= 10 ordered expiry pairs
    <= 24 strikes/right/expiry
    <= 480 bounded contract references/request

Hard generation ceilings remain:
    64 candidates/operator/request
    512 candidates/request
    98,816 candidates globally
    98,816 == 193 * 512

Disk governance
---------------
Hard floor:
    70 GiB

Reserve:
    5 GiB

v1448 uses the physically accepted v1440 one-request candidate + frozen
validation JSONL sizes to estimate bytes/candidate, extrapolates to the
98,816-candidate worst case, then applies an additional 4x artifact overhead
allowance.

The post-estimated-run free space must remain above the 70 GiB floor.

No advancement yet
------------------
Even on success:
    population-wide generation remains unauthorized
    workflow/current is not mutated

This preserves:
    CLOSE -> DOCUMENT -> MARK ACCEPTED -> ADVANCE

Success:
    POPULATION_193_REQUEST_BOUNDED_GENERATION_READINESS_RECONCILED_ACCEPTED

Next:
    DOCUMENT_193_REQUEST_BOUNDED_GENERATION_READINESS_COMPLETE_ACCEPTED

Only after that closure may the 193-request generation run be authorized.
