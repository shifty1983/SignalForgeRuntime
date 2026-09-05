SignalForge one-request current-date bounded Construction canary
v1.0.440

Prerequisite
------------
v1439:
    DIAGONAL_DISTINCT_STRIKE_FROZEN_GRAMMAR_RECONCILED_DOCUMENTED_COMPLETE_ACCEPTED

Authorized scope
----------------
Exactly one distinct current-date Construction request.

This package does NOT run all 193 requests.

Canary request selection
------------------------
The canary is not hand-picked.

v1440:
    reads all 193 accepted v1413 request envelopes
    binds them to the accepted full v1120 168,416-contract universe
    computes contract counts for all 193 symbols
    computes the median contract count
    selects the request whose contract count is closest to the median
    breaks ties by symbol

Selection policy:
    CLOSEST_TO_MEDIAN_FULL_V1120_CONTRACT_COUNT_THEN_SYMBOL

This is intended to be a representative, deterministic plumbing canary rather
than a maximum-liquidity or best-looking symbol.

Live inputs
-----------
Request:
    v1413 accepted 193 request envelopes

Contracts:
    exact full v1120 universe
    required validation:
        168,416 rows
        193 symbols
        84,208 calls
        84,208 puts
        decision date includes 2026-08-27
        full spot coverage
        full delta coverage

Forecast:
    exact selected symbol / 2026-08-27
    exact horizons 5 / 10 / 20 / 40 / 60
    expected_absolute_move required for every horizon

Universe discovery
------------------
The exact v1120 source is resolved first from v1421/v1422 evidence paths.
A narrow filename fallback searches only explicit *v1120* artifacts.

A source is accepted only if it physically reproduces the locked 168,416-row,
193-symbol, 84,208-call, 84,208-put authority with full spot/delta coverage.

Forecast discovery
------------------
The accepted request envelope and workflow/current provenance are used first.
A narrow current_run search is then limited to forecast JSONL/CSV candidates.

The source is accepted only if it yields exactly one current 2026-08-27 row
for each of the five Forecast horizons with expected_absolute_move available.

Canary generation
-----------------
Only the selected symbol's contracts are passed to:

    bounded_candidate_generator.py

The bounded pools must respect:
    <= 10 expiries
    <= 10 ordered expiry pairs
    <= 24 strikes/right/expiry

Generated candidates must respect:
    <= 64/operator/request
    <= 512/request
    unique candidate keys
    zero equal-strike diagonals

Determinism
-----------
The same one request is generated twice in memory.

The exact candidate-key sequence must match.

This is still one distinct request; the replay is a deterministic self-check,
not a second request canary.

Frozen validation
-----------------
Every emitted candidate must pass:

    frozen _validated()
    frozen iter_family_candidates()
    exact canonical leg-multiset membership

Acceptance is 100% parity over every candidate the live request emits.

No requirement is made that all 16 operators appear on this one symbol.
Operator availability is data-dependent and all 16 grammars were already
proven by the v1439 synthetic frozen-parity closure.

Governance
----------
This gate uses live current-date inputs but does not:
    mutate source
    mutate workflow/current
    run the 193-request population
    perform final economic ranking
    perform Forecast-conditioned valuation
    advance to Execution/Fill

Opportunity context remains present at the request layer but is not yet
consumed by the generator. That remains an explicit integration item before
the 193-request generation is authorized.

Disk governance:
    hard free-space floor 70 GiB
    5 GiB reserve
    preflight requires post-reserve free space >= 70 GiB

Success
-------
    ONE_REQUEST_CURRENT_DATE_BOUNDED_CONSTRUCTION_CANARY_ACCEPTED

Next
----
    DOCUMENT_ONE_REQUEST_CURRENT_DATE_CANARY_COMPLETE_ACCEPTED
