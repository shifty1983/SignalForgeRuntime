# SignalForge Six-Layer Decision Contract v1

## Architectural rule

Backtest owns chronology, replay, and evaluation. Core engines own decision logic.

The production decision flow is:

1. State estimation
2. Forecasting
3. Opportunity characterization
4. Structure construction/search
5. Execution assessment
6. Portfolio allocation

The same interfaces are called by current/paper decisions and by chronology-safe historical replay.

## Boundary rules

### State
Consumes only information visible at the decision timestamp. Produces a market/state representation.
It does not select a strategy.

### Forecasting
Predicts payoff drivers and uncertainty: expected return/direction, move magnitude/distribution,
realized volatility, IV change, IV-realized spread, skew/term structure, timing and path/tail risk.
It does not select an option structure.

### Opportunity
Normalizes state + forecasts into a strategy-independent opportunity representation. This is where
comparable desirability features should live.

### Construction
Searches rule-compliant structure families and geometries. Historical strategy-family expectancy may
be a prior/feature, but strategy family is not the top-level architecture.

### Execution
Estimates fill probability, slippage, cost, capacity and execution confidence. Execution feasibility
is separate from payoff desirability.

### Portfolio
Makes the final cross-candidate ranking/allocation decision using expected payoff, probability/tail
behavior, convexity, exposures, correlation, capital and execution confidence.

## Backtest contract

Historical replay creates a `DecisionContext` from only data visible at `as_of`, invokes the same
`SixLayerDecisionPipeline` used by current/paper operation, then evaluates the resulting decision
against subsequently observed outcomes.

Historical outcome labels must never enter `DecisionContext`, `MarketState`, `ForecastBundle`,
`Opportunity`, `StructureCandidate`, `ExecutionAssessment`, or the pre-trade portfolio decision.

## Migration policy

Existing core engines should be adapted, not rewritten, when they already own correct behavior.
Script/backtest logic is moved behind these interfaces only after a frozen-input parity test proves
the adapter reproduces the accepted behavior.

No strategy logic should remain exclusively in the backtest once its layer is migrated.
