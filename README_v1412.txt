SignalForge bounded Construction/Search request contract exact rebind
v1.0.412

Prerequisite:
    v1411 OPPORTUNITY_EXACT_FORECAST_JOIN_BINDING_RECONCILED_READY

Exact Opportunity binding:
    symbol_path        = symbol
    decision_date_path = decision_date
    horizon_path       = horizon_days

Purpose:
    Rebind the v1410 Construction/Search request contract using the exact
    Opportunity paths proven by v1411.

No Construction semantics change.

Accepted request shape:
    193 requests
    one request per (symbol, decision_date)
    5 horizon rows per request
    horizons = 5 / 10 / 20 / 40 / 60
    965 total horizon rows

v1412 independently revalidates:
    Forecast 965 keys
    Opportunity 965 keys with exact v1411 binding
    physical Forecast 965 keys
    exact equality of all three keysets
    exact equality of all 193 request-identity sets
    5 horizons per symbol
    193 symbols per horizon
    zero-change physical policy across all 965 horizon rows

Locked governance:
    Forecast = QUANTITATIVE_AUTHORITY
    Opportunity = CHARACTERIZATION_CONTEXT
    Strategy Family Eligibility = false
    strategy-family selection authority = false
    historical expectancy primary live ranker = false
    positive/negative expectancy eligibility filter = false
    full Cartesian structure materialization = false
    candidate generation = lazy/streaming bounded generation

Still intentionally unbound:
    hard numeric search caps
    option-contract universe for candidate enumeration

This stage does NOT:
    materialize the 193 request envelopes
    enumerate structures
    generate candidates
    mutate Forecast
    mutate Opportunity
    mutate workflow/current

Success:
    BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_EXACTLY_REBOUND_ACCEPTED

Next:
    MATERIALIZE_193_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_ENVELOPES
