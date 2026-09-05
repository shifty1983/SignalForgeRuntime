SignalForge prespecified Forecast-conditioned hard search-cap policy
v1.0.426

Prerequisites
-------------
v1422:
    FULL_V1120_PROFILED_AND_FORECAST_CONDITIONED_SEARCH_DIMENSIONS_BOUND_ACCEPTED

v1425:
    CONSTRUCTION_SEARCH_REBUILD_FOUNDATION_DOCUMENTED_COMPLETE_ACCEPTED

Purpose
-------
Lock deterministic numeric SEARCH budgets from the already accepted v1422
distributions before any topology operator is allowed to generate structures.

This is a policy lock only. It generates zero structures.

Observed v1422 anchors
----------------------
Forecast horizons:
    5 / 10 / 20 / 40 / 60 days

Expirations per symbol:
    median = 4
    p75    = 10
    p90    = 17
    max    = 31

Strikes per symbol/expiration/right:
    p10    = 21
    p25    = 25
    median = 38
    p75    = 65
    p90    = 117.5
    max    = 321

Spot coverage:
    100%

Delta coverage:
    100%

Prespecified caps
-----------------
Expiry anchors:
    max 2 actual expiries per Forecast horizon:
        nearest same-or-earlier
        nearest same-or-later

    dedupe across horizons

    max unique expiries/request:
        2 x 5 = 10

This also equals the accepted v1422 p75 expirations per symbol.

Multi-time expiry pairs:
    one best ordered actual expiry pair per ordered Forecast horizon pair

    C(5,2) = 10 maximum pairs/request

Strike anchors:
    max 24 strikes per right per expiry

Derivation:
    largest even integer <= v1422 p25 strike count (25)

Coordinates:
    ATM
    Forecast-move units
    absolute delta anchors

Calls and puts both remain searchable.

Partner strikes:
    max 4 partner strikes per anchor

Leg-reference upper bound:
    10 expiries x 2 rights x 24 strikes
    = 480 references/request

Candidate budgets:
    max 64 candidates/operator/request
    max 512 candidates/request
    max 98,816 candidates globally
        193 x 512

Operator count:
    no hard operator-count cap yet

All accepted Construction-native operators may compete, subject to:
    per-operator cap
    request-global cap
    deterministic coverage-first scheduling

Anti-explosion rules
--------------------
Required:
    lazy or streaming generation
    stop generation when budget is exhausted

Forbidden:
    full Cartesian materialization
    all strike-pair enumeration
    all expiry-pair enumeration
    generate-everything-then-truncate

Search priority is NOT final live ranking.

Search priority may use:
    Forecast horizon proximity
    Forecast move coordinates
    delta / ATM coverage
    topology diversity
    Opportunity only as context/tiebreak support

Search priority may NOT use:
    Strategy Family Eligibility
    historical expectancy
    positive/negative expectancy eligibility

This stage does NOT:
    finalize topology operator registry
    enumerate structures
    generate candidates
    perform valuation
    mutate workflow/current

Success
-------
    PRESPECIFIED_FORECAST_CONDITIONED_HARD_SEARCH_CAP_POLICY_LOCKED_ACCEPTED

Next
----
    DOCUMENT_CONSTRUCTION_SEARCH_HARD_CAP_POLICY_COMPLETE_ACCEPTED
