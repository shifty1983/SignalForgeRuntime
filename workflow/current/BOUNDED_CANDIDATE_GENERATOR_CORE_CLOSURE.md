# Forecast-Conditioned Bounded Candidate-Generator Core Closure

Status: **COMPLETE_ACCEPTED**

Decision: `FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_DOCUMENTED_COMPLETE_ACCEPTED`

Overall Construction/Search rebuild remains **ACTIVE_UPDATE**.

## Prospective core authority

`src/signalforge/engines/construction/bounded_candidate_generator.py`

The installed module imports successfully and its `validate_core_contract()` returns zero blockers.

## Accepted generator capabilities

The core consumes the accepted five-horizon Forecast bundle and normalized option contracts, builds bounded actual-expiry and strike pools, and emits candidates lazily through all 16 accepted Construction-native topology operators.

Hard limits remain:
- 2 expiry anchors per Forecast horizon.
- 10 unique expiries per request.
- 10 ordered multi-time expiry pairs.
- 24 strikes per right per expiry.
- 4 partner strikes per anchor.
- 64 candidates per operator per request.
- 512 candidates per request.
- 98,816 candidates globally.

## Synthetic acceptance

Synthetic live-data usage: **False**.

The self-test emitted **512** candidates with full **16-operator** coverage, zero grammar violations, and zero duplicate candidate keys. Round-robin first-round coverage was proven.

Synthetic operator counts:

- `bear_call_credit_spread`: 32 synthetic candidates
- `bear_put_debit_spread`: 32 synthetic candidates
- `bull_call_debit_spread`: 32 synthetic candidates
- `bull_put_credit_spread`: 32 synthetic candidates
- `call_calendar`: 32 synthetic candidates
- `long_call`: 32 synthetic candidates
- `long_put`: 32 synthetic candidates
- `long_straddle`: 32 synthetic candidates
- `long_strangle`: 32 synthetic candidates
- `put_calendar`: 32 synthetic candidates
- `call_diagonal`: 32 synthetic candidates
- `iron_butterfly`: 32 synthetic candidates
- `iron_condor`: 32 synthetic candidates
- `long_call_butterfly`: 32 synthetic candidates
- `long_put_butterfly`: 32 synthetic candidates
- `put_diagonal`: 32 synthetic candidates

## Authority exclusions

Strategy Family Eligibility has no authority. Old Stage04 strategy mapping is not used. Historical expectancy is not a search input or primary live ranker. Full Cartesian generation and generate-then-truncate remain forbidden.

## Stage-model preservation

The granular `04a...04k` workflow records and statuses are preserved exactly. This is a workflow-level rebuild checkpoint and does not repurpose any historical stage record.

## Still not authorized

The generator is not yet bound to the frozen v1.5.46 validators. No current-date one-request canary or 193-request live generation has run. Live candidate generation remains unauthorized. Forecast-conditioned economic valuation and Execution/Fill remain downstream.

## Next gate

`BIND_BOUNDED_CANDIDATE_GENERATOR_TO_FROZEN_V1546_VALIDATORS`
