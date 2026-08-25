# SignalForge Forecasting Engine v1

## Architectural role

Forecasting is the first new six-layer engine. It is not an alias for historical strategy
expectancy and it does not choose strategy families.

The initial engine estimates strategy-independent forward payoff drivers:

- expected underlying return
- probability of positive underlying return
- expected absolute move
- forward realized volatility
- implied-volatility change
- IV-versus-realized spread
- skew
- term structure
- downside and upside return tails
- drawdown before upside / adverse excursion timing

These map directly to the existing `ForecastBundle` contract.

## Baseline model

`ChronologySafeEmpiricalForecastingEngine` is deliberately simple and auditable.

For a requested horizon it uses only historical rows where:

`target_end < DecisionContext.as_of`

This is stronger than merely requiring the feature timestamp to be historical. A row whose
forward outcome window has not fully completed by the decision timestamp cannot participate.

The conditioning hierarchy is:

1. symbol + State regime + horizon
2. symbol + horizon
3. regime + horizon
4. global + horizon

The narrowest cohort satisfying the minimum sample count wins. If no cohort satisfies the
threshold, the largest available completed cohort is used and marked below-minimum.

## Important distinction from expectancy

Forecast history must be generated from the full observable market/option universe, not selected
trades or winning strategies.

Strategy expectancy answers:
"How did a particular trade/structure behave historically?"

Forecasting answers:
"What market/payoff drivers are likely from the information visible now?"

The Opportunity and Construction layers consume Forecasting later.

## Data contract still to build

The engine requires chronology-safe `forecast_history_rows`. The next implementation gate is to
materialize these rows from canonical underlying price and option-market data.

Required identity fields:

- symbol
- feature_as_of
- target_end
- horizon_days
- regime (optional but strongly preferred)

Target fields:

- forward_return
- forward_absolute_move
- forward_realized_volatility
- forward_implied_volatility_change
- forward_iv_realized_spread
- forward_skew
- forward_term_structure
- forward_drawdown_before_upside

No selected-strategy or portfolio outcome is an allowed target source.
