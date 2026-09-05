SignalForge Opportunity characterization scheduling-contract reconciliation
v1.0.443

Why this is next
----------------
v1442 closed the one-request current-date Construction canary.

The remaining explicit integration gap is:
    opportunity_consumed_by_generator = false
    opportunity_adapter_pending = true

The 193-request run is still unauthorized.

v1443 therefore inspects and binds the exact Opportunity CHARACTERIZATION
contract before any source implementation.

Accepted source
---------------
    artifacts/current_run/03_opportunity/
    signalforge_forecast_native_opportunity_v1519.jsonl

Required physical population:
    965 rows
    193 symbols
    193 symbol/date requests
    exact horizons [5,10,20,40,60] for every request
    exact join to all 193 accepted v1413 request envelopes

Field classification
--------------------
Every scalar field path is inventoried and classified as one of:

    IDENTITY_BINDING

    CHARACTERIZATION_CONTEXT_CANDIDATE

    LEGACY_STRATEGY_AUTHORITY_FORBIDDEN_FOR_SCHEDULING

    HISTORICAL_EXPECTANCY_FORBIDDEN_FOR_SCHEDULING

    METADATA_NOT_SCHEDULING_INPUT

Legacy strategy-family fields are allowed to exist historically in the
Opportunity artifact, but they are explicitly forbidden from becoming
Construction authority.

Historical expectancy fields, if any exist, are also explicitly forbidden
from bounded-search scheduling.

Scheduler authority contract
----------------------------
Opportunity is:
    CHARACTERIZATION_CONTEXT_ONLY

Opportunity MAY:
    reorder operator scheduling after coverage requirements are satisfied
    reorder strike/expiry search priority within the locked pools
    act as deterministic tie-breaking context

Opportunity MAY NOT:
    eliminate a topology operator
    change the hard numeric caps
    change bounded-risk policy
    override Forecast quantitative authority
    become the final live ranker
    restore Strategy Family Eligibility
    use historical expectancy as search authority

The accepted round-robin coverage-first rule remains intact.

This gate does NOT:
    mutate source
    mutate workflow/current
    generate candidates
    run the 193-request population
    start Forecast-conditioned valuation
    advance to Execution/Fill

Disk governance:
    70 GiB hard floor
    5 GiB reserve

Success
-------
    OPPORTUNITY_CHARACTERIZATION_SCHEDULING_INPUT_CONTRACT_RECONCILED_ACCEPTED

Next
----
    INSTALL_OPPORTUNITY_CONTEXT_SCHEDULING_ADAPTER_AND_RUN_MCHI_ABLATION

The MCHI ablation is intentionally the same representative request already
accepted in v1440/v1442, so the only changed variable will be Opportunity
scheduling context.
