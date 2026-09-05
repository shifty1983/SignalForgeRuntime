# SignalForge Current Architecture Decisions

**Locked:** 2026-08-28  
**Workflow contract:** 1.0.136

These decisions capture the architecture agreed for the current forward system.
They are intended to prevent accidental drift during implementation.

## D001 — Six-problem live decision architecture

State -> Forecast -> Opportunity -> Construction/Search -> Execution/Fill -> Portfolio Allocation.

## D002 — No Strategy Family Eligibility in current live path

Do not insert Strategy Family Eligibility between Opportunity and Construction/Search.

## D003 — Forecast remains quantitative authority

Opportunity supplies characterization/context; it does not duplicate Forecast numeric payloads.

## D004 — Bounded forecast-conditioned Construction

Do not enumerate the full grammatical contract Cartesian universe. Use actual expirations, forecast-conditioned strike geometry, and the live Construction registry/validators.

## D005 — Forecast-conditioned valuation replaces historical expectancy as live structure selector

Historical expectancy is demoted from the primary live ranking mechanism to calibration, validation, prior/shrinkage, and model-monitoring evidence.

## D006 — Execution/Fill model is required and separate

Do not fold liquidity/fill heuristics into theoretical Construction valuation. The Execution/Fill layer remains required after theoretical candidate valuation/retention.

## D007 — Repricing is an internal Construction/Search capability

Build forecast-horizon mark-to-market repricing as part of the valuation subsystem inside Construction/Search, not as a new top-level decision stage.

## D008 — Multi-time valuation for cross-expiry structures

Calendars/diagonals may require settlement of a near leg before the main forecast horizon and mark-to-market valuation of surviving legs later. Scenario valuation must support this path.

## D009 — Forecast descriptors are not a presumed three-moment joint distribution

Use the producer-native v1.4.8 semantic contract. Build an explicit downstream scenario model rather than imposing the retired v1.0.132 cross-field moment identity.

## D010 — Separate theoretical value from executable value

Construction/Search produces theoretical forecast-conditioned value. Execution produces fill/slippage/cost/capacity estimates. Portfolio consumes execution-adjusted value.


## Historical expectancy

Historical expectancy remains valuable, but it is **not the primary live
structure selector**.

Allowed roles:

- historical calibration
- forecast validation
- valuation calibration
- model residual/error analysis
- prior/shrinkage evidence where explicitly designed
- execution calibration once fill outcomes exist
- portfolio calibration/monitoring

Prohibited default role:

> Do not restore historical expectancy as the primary live structure eligibility/ranking stage without an explicit architecture decision change.

## Current next implementation

`04h_mark_to_market_pricer`

Build a forecast-horizon mark-to-market repricing kernel canary. This is an
internal Construction/Search valuation capability. It does not replace the
required downstream Execution/Fill model.
