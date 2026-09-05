SignalForge population-wide 193-request bounded Construction generation
v1.0.451

Prerequisite
------------
v1450:
    POPULATION_193_REQUEST_BOUNDED_GENERATION_READINESS_DOCUMENTED_COMPLETE_ACCEPTED

Authorized scope
----------------
Run exactly the accepted 193 current-date Construction requests.

Inputs
------
Requests:
    v1413 193 symbol/date request envelopes

Option universe:
    artifacts/current_run/04_current_option_chain/
    signalforge_current_option_chain_20260827_v1120.jsonl

Required:
    168,416 contracts
    193 symbols
    84,208 calls
    84,208 puts

Forecast:
    accepted current calibrated Forecast
    965 rows
    193 symbols
    horizons 5 / 10 / 20 / 40 / 60

Opportunity:
    accepted forecast-native Opportunity v1.5.19
    965 rows
    193 symbols
    exact Forecast/Opportunity symbol/date/horizon join

Opportunity role
----------------
Opportunity is consumed only through the generator's installed deterministic
tie-break interface.

The harness introspects generate_bounded_candidates() and requires exactly one
Opportunity parameter.

Supported exact parameter names:
    opportunity_bundle
    opportunity_rows
    opportunity_context
    opportunity

Any unexpected required interface blocks before population generation.

Opportunity does not:
    change topology membership
    change hard caps
    act as Strategy Family Eligibility
    introduce historical expectancy ranking

Request order
-------------
Deterministic:
    symbol ascending

Global budget
-------------
One shared GenerationBudget:
    98,816

This equals the locked worst-case:
    193 requests x 512 candidates/request

Hard limits
-----------
    <= 10 selected expiries/request
    <= 10 ordered expiry pairs/request
    <= 480 bounded contract references/request
    <= 24 strikes/right/expiry
    <= 64 candidates/operator/request
    <= 512 candidates/request
    <= 98,816 candidates globally

Population validation
---------------------
Every emitted candidate is immediately checked through the accepted frozen
v1.5.46 adapter:

    frozen _validated()
    frozen iter_family_candidates()
    exact leg-multiset membership

Required:
    zero frozen-invalid candidates
    zero validation exceptions
    one frozen input-validator invocation per candidate
    one frozen family-generator invocation per candidate
    globally unique candidate keys

Every request must emit at least one candidate.

Artifacts
---------
On success:
    population_193_request_bounded_candidates_v1451.jsonl
    population_193_request_frozen_validation_v1451.jsonl
    population_193_request_generation_summary_v1451.jsonl
    population_193_request_bounded_construction_generation_result_v1451.json

If blocked, the large row artifacts are retained with `.partial.jsonl`
filenames and the result identifies exact request-level blockers. No workflow
state is promoted.

Governance
----------
This gate:
    executes the population-wide bounded generation
    uses Forecast quantitative authority
    uses Opportunity deterministic tie-break context
    uses the frozen validator oracle
    does not mutate source
    does not mutate workflow/current
    does not perform Forecast-conditioned valuation
    does not advance to Execution/Fill

Strategy Family Eligibility:
    false

Historical expectancy search input:
    false

Old Stage04 mapping:
    false

Full Cartesian materialization:
    false

Disk governance:
    70 GiB hard floor
    5 GiB reserve

Success
-------
    POPULATION_193_REQUEST_BOUNDED_CONSTRUCTION_GENERATION_ACCEPTED

Next on success
---------------
    DOCUMENT_POPULATION_193_REQUEST_BOUNDED_GENERATION_COMPLETE_ACCEPTED

Next on failure
---------------
    RECONCILE_ONLY_REPORTED_V1451_POPULATION_BLOCKERS
