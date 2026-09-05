SignalForge 193-request bounded generation readiness workflow closure
v1.0.450

Repair scope
------------
v1449 failed before workflow staging/promotion.

The v1448 readiness artifact was successfully found and read, but v1449
validated console-label names as if they were top-level JSON keys.

v1448's actual accepted JSON contract is intentionally nested under:

    closed_predecessors
    request_population
    option_universe
    forecast_population
    opportunity_population
    population_bounded_pool_preflight
    generation_caps
    disk_readiness
    core_binding
    governance

That is why every v1449 preflight value appeared as None.

v1450 changes only the evidence binding used by the workflow closure.

It projects the actual nested v1448 evidence into the same locked semantic
expectations used by v1449. It does NOT recompute readiness and does NOT rerun
candidate generation.

Exact locked v1448 expectations remain:
    193 requests / 193 symbols
    168,416 contracts / 193 symbols
    84,208 calls / 84,208 puts
    965 Forecast rows / 193 symbols / 193 rows each horizon
    965 Opportunity rows / 193 symbols / exact Forecast key join
    Opportunity characterization context fraction 1.0
    median contracts/symbol 312
    zero contractless symbols
    zero one-sided symbols
    zero symbols with invalid required contract fields
    bounded pool preflight 193 / errors 0
    max selected expiries 9
    max ordered expiry pairs 10
    max bounded contract references 432
    max strike pool 24
    64 candidates/operator/request
    512 candidates/request
    98,816 global
    global cap = 193 x 512
    disk headroom ready
    Opportunity consumed as deterministic tiebreak only
    operator membership preserved
    hard caps unchanged
    no SFE authority
    no historical expectancy search input
    no old Stage04 mapping
    no Cartesian materialization
    no population generation yet
    no valuation
    no Construction close
    no Execution/Fill advance

v1450 additionally requires the nested v1448 bounded-pool detail JSONL path
to exist physically and match the SHA-256 stored in v1448.

Workflow record materialization is also corrected so disk-readiness metrics
and bounded-pool provenance are written from the nested v1448 contract rather
than as None.

On success v1450:
    documents the 193-request readiness sublayer COMPLETE_ACCEPTED
    preserves stages[] exactly
    preserves all existing granular 04-stage statuses
    authorizes population-wide bounded Construction generation
    keeps valuation, Construction closure, and Execution/Fill unauthorized

No source mutation.
No candidate generation.
No readiness rerun.

Success:
    POPULATION_193_REQUEST_BOUNDED_GENERATION_READINESS_DOCUMENTED_COMPLETE_ACCEPTED

Next:
    RUN_POPULATION_WIDE_193_REQUEST_BOUNDED_CONSTRUCTION_GENERATION
