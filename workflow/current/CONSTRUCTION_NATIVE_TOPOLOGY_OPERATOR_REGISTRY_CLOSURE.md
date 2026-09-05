# Construction-Native Topology Operator Registry Closure

Status: **COMPLETE_ACCEPTED**

Decision: `CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_DOCUMENTED_COMPLETE_ACCEPTED`

Overall Construction/Search rebuild remains **ACTIVE_UPDATE**.

## Prospective core authority

`src/signalforge/engines/construction/search_topology_registry.py`

The installed core registry imports successfully and its own `validate_registry()` returns zero blockers.

## Accepted Construction-native operators

- `bear_call_credit_spread`
- `bear_put_debit_spread`
- `bull_call_debit_spread`
- `bull_put_credit_spread`
- `call_calendar`
- `long_call`
- `long_put`
- `long_straddle`
- `long_strangle`
- `put_calendar`
- `call_diagonal`
- `iron_butterfly`
- `iron_condor`
- `long_call_butterfly`
- `long_put_butterfly`
- `put_diagonal`

Total bounded operators: **16**.

The four multi-time operators are `call_calendar`, `put_calendar`, `call_diagonal`, and `put_diagonal`. Their expiry relation is locked to **front DTE < back DTE**.

## Explicit exclusions

- `short_call` — unbounded risk; excluded
- `short_put` — unbounded risk; excluded
- `short_straddle` — unbounded risk; excluded
- `short_strangle` — unbounded risk; excluded

No registered source family remains unknown.

## Budget binding

- **64** candidates/operator/request hard ceiling.
- **512** candidates/request hard ceiling.
- **98,816** global hard ceiling.
- The raw operator ceiling is 16 × 64 = **1,024**, so the 512 request-global budget is authoritative.
- Operator ceilings are not reservations.
- Scheduling is round-robin topology coverage first, then Forecast-conditioned search priority.

## Authority rules

Strategy Family Eligibility has no authority. Old Stage04 strategy mappings are not used. Historical expectancy is not a search scheduler or primary live ranker. Full Cartesian materialization remains forbidden.

## Stage-model preservation

The granular `04a...04k` workflow records and statuses are preserved exactly. This is a workflow-level rebuild checkpoint and does not repurpose any historical Construction stage record.

## Still not authorized

No structure enumeration or candidate generation has started. The next step is to build the prospective bounded candidate-generator core that consumes the accepted request envelopes, full v1120 universe, hard-cap policy, and this topology registry.

## Next gate

`BUILD_FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE`
