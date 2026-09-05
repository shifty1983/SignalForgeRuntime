SignalForge materialize 193 Construction/Search request envelopes
v1.0.413

Prerequisite
------------
v1412:
    BOUNDED_FORECAST_OPPORTUNITY_CONSTRUCTION_SEARCH_REQUEST_CONTRACT_EXACTLY_REBOUND_ACCEPTED

Purpose
-------
Materialize the 193 request envelopes defined by the accepted Construction/Search
input contract.

Materialization cardinality:
    193 envelopes
    one envelope per (symbol, decision_date)
    5 ordered horizons per envelope
    horizons = 5 / 10 / 20 / 40 / 60
    965 total horizon references

Envelope design
---------------
The envelopes are intentionally lightweight.

They DO contain:
    deterministic request_id
    symbol
    decision_date
    contract hash
    Forecast authority path/hash
    Opportunity authority path/hash
    physical Forecast authority path/hash
    five horizon references
    source line numbers
    canonical source-row hashes
    locked input roles
    locked governance state

They DO NOT embed:
    Forecast rows
    Opportunity rows
    option contracts
    strikes
    expirations
    structures
    candidates
    Strategy Family Eligibility
    historical expectancy
    numeric search caps

Search state after v1413:
    request materialization = true
    option-contract universe binding = false
    hard search caps binding = false
    structure enumeration = false
    candidate generation = false
    valuation = false

The envelope records explicitly keep:
    hard_search_caps = null
    option_contract_universe = null
    structure_enumeration_authorized = false
    candidate_generation_authorized = false

No input authority or workflow/current file is modified.

Success
-------
    CONSTRUCTION_SEARCH_193_REQUEST_ENVELOPES_MATERIALIZED_ACCEPTED

Next
----
    BIND_CURRENT_OPTION_CONTRACT_UNIVERSE_TO_193_CONSTRUCTION_SEARCH_REQUESTS
