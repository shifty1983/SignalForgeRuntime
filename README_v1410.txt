SignalForge bounded Forecast + Opportunity -> Construction/Search request
contract v1.0.410

Prerequisite
------------
v1409:
    FORECAST_TO_OPPORTUNITY_HANDOFF_DOCUMENTED_COMPLETE_ACCEPTED

Purpose
-------
Bind the replacement interface into Construction/Search before enumerating any
structures.

This stage is intentionally a CONTRACT BINDING ONLY.

Request cardinality
-------------------
The accepted input surfaces contain:

    193 symbols
    5 horizons per symbol
    965 exact horizon keys

Construction/Search should NOT create 965 independent searches.

The bounded request unit is:

    one request per (symbol, decision_date)

Each request carries the full ordered horizon bundle:

    5
    10
    20
    40
    60 days

Therefore current request count:

    193

This preserves the full forward path for structure search and prevents horizon
rows from becoming independent strategy-family-style gates.

Input roles
-----------
Forecast:
    QUANTITATIVE_AUTHORITY

Physical Forecast:
    separate additive physical surface

Opportunity:
    CHARACTERIZATION_CONTEXT

Prohibited live authorities
---------------------------
    Strategy Family Eligibility
    strategy-family selection authority
    historical expectancy as primary live ranker
    positive/negative expectancy eligibility filtering
    full Cartesian structure materialization

Historical expectancy remains available later only for:
    calibration
    validation
    priors
    shrinkage
    historical evidence
    residual diagnostics

Construction/Search policy
--------------------------
    bounded
    Forecast-conditioned
    lazy/streaming candidate generation
    repricing internal to Construction/Search
    no full Cartesian materialization

Hard search caps MUST be declared and accepted before candidate execution.

The option-contract universe is NOT bound in this stage.
It is a separate required gate before candidate enumeration.

This stage does NOT:
    materialize request envelopes
    bind the option-contract universe
    enumerate structures
    generate candidates
    run valuation
    mutate Forecast
    mutate Opportunity
    mutate workflow/current

Success
-------
    BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_BOUND_ACCEPTED

Next
----
    MATERIALIZE_193_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_ENVELOPES
