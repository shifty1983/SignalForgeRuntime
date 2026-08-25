# SignalForge Calibrated Multi-Target Forecasting v1.4.8

## Frozen evidence

v1.4.7 used:
- development: 2023-01-01 through 2024-12-31
- untouched holdout: 2025-01-01 through 2026-04-30

The selected target-specific policy was supported on holdout.

Important interpretation:
- expected return remains global for every horizon;
- probability-up receives only modest conditional refinement;
- absolute move, realized volatility, skew, and term structure showed material out-of-sample lift;
- strategy selection / historical winners are not Forecasting inputs.

## Authority

`CalibratedMultiTargetForecastingEngine` is the frozen Forecasting decision engine.

`ChronologySafeForecastHistoryStore` owns historical Forecasting data lookup and enforces:
`target_end < DecisionContext.as_of`

The engine selects a separately frozen policy for every target/horizon.

## Integration boundary

Current workflow remains unchanged in v1.4.8.

Before shadow-binding Forecasting after State, the next gate must reconcile the live State regime
encoding with the composite regime encoding used by Forecast training. This is a small semantic
compatibility check, not a new architecture audit.
