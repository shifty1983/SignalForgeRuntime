from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite
from statistics import fmean
from typing import Any, Iterable, Mapping, Sequence

from signalforge.decision_architecture.contracts import (
    DecisionContext,
    ForecastBundle,
    MarketState,
)


FORECAST_HISTORY_KEY = "forecast_history_rows"

TARGET_FIELDS = (
    "forward_return",
    "forward_absolute_move",
    "forward_realized_volatility",
    "forward_implied_volatility_change",
    "forward_iv_realized_spread",
    "forward_skew",
    "forward_term_structure",
    "forward_drawdown_before_upside",
)


class ForecastHistoryError(ValueError):
    """Raised when forecast history violates the chronology-safe contract."""


@dataclass(frozen=True)
class ForecastHistoryRow:
    """One completed historical forecast observation.

    `feature_as_of` is when the predictors/state were known.
    `target_end` is when the forward target window finished.

    A row may be used at decision time T only when target_end < T. This prevents
    partially or fully future outcomes from entering the forecast estimate.
    """

    symbol: str
    feature_as_of: datetime
    target_end: datetime
    horizon_days: int
    regime: str | None = None

    forward_return: float | None = None
    forward_absolute_move: float | None = None
    forward_realized_volatility: float | None = None
    forward_implied_volatility_change: float | None = None
    forward_iv_realized_spread: float | None = None
    forward_skew: float | None = None
    forward_term_structure: float | None = None
    forward_drawdown_before_upside: float | None = None

    provenance: Mapping[str, Any] | None = None


def _to_datetime(value: Any, field: str) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ForecastHistoryError(f"{field} cannot be empty")
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ForecastHistoryError(f"invalid {field}: {value!r}") from exc
    raise ForecastHistoryError(f"{field} must be datetime/date/ISO string")


def _finite_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if isfinite(x) else None


def _normalize_history_row(row: ForecastHistoryRow | Mapping[str, Any]) -> ForecastHistoryRow:
    if isinstance(row, ForecastHistoryRow):
        return row
    if not isinstance(row, Mapping):
        raise ForecastHistoryError("forecast history rows must be mappings or ForecastHistoryRow")

    symbol = str(row.get("symbol") or "").strip().upper()
    if not symbol:
        raise ForecastHistoryError("forecast history row missing symbol")

    horizon_raw = row.get("horizon_days")
    try:
        horizon_days = int(horizon_raw)
    except (TypeError, ValueError) as exc:
        raise ForecastHistoryError(f"invalid horizon_days: {horizon_raw!r}") from exc
    if horizon_days <= 0:
        raise ForecastHistoryError("horizon_days must be positive")

    return ForecastHistoryRow(
        symbol=symbol,
        feature_as_of=_to_datetime(row.get("feature_as_of"), "feature_as_of"),
        target_end=_to_datetime(row.get("target_end"), "target_end"),
        horizon_days=horizon_days,
        regime=(str(row["regime"]).strip() if row.get("regime") is not None else None),
        forward_return=_finite_float(row.get("forward_return")),
        forward_absolute_move=_finite_float(row.get("forward_absolute_move")),
        forward_realized_volatility=_finite_float(row.get("forward_realized_volatility")),
        forward_implied_volatility_change=_finite_float(
            row.get("forward_implied_volatility_change")
        ),
        forward_iv_realized_spread=_finite_float(row.get("forward_iv_realized_spread")),
        forward_skew=_finite_float(row.get("forward_skew")),
        forward_term_structure=_finite_float(row.get("forward_term_structure")),
        forward_drawdown_before_upside=_finite_float(
            row.get("forward_drawdown_before_upside")
        ),
        provenance=row.get("provenance") if isinstance(row.get("provenance"), Mapping) else None,
    )


def _aware_key(dt: datetime) -> float:
    # timestamp() handles aware datetimes. Naive datetimes are compared by their
    # nominal local components rather than silently assigning a timezone.
    if dt.tzinfo is not None:
        return dt.timestamp()
    return (
        dt.toordinal() * 86400.0
        + dt.hour * 3600.0
        + dt.minute * 60.0
        + dt.second
        + dt.microsecond / 1_000_000.0
    )


def _mean(rows: Sequence[ForecastHistoryRow], field: str) -> float | None:
    vals = [
        value
        for row in rows
        if (value := getattr(row, field)) is not None and isfinite(value)
    ]
    return fmean(vals) if vals else None


def _quantile(values: Sequence[float], q: float) -> float | None:
    vals = sorted(v for v in values if isfinite(v))
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    pos = (len(vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    frac = pos - lo
    return vals[lo] * (1.0 - frac) + vals[hi] * frac


def _return_distribution(rows: Sequence[ForecastHistoryRow]) -> Mapping[str, Any]:
    vals = [
        row.forward_return
        for row in rows
        if row.forward_return is not None and isfinite(row.forward_return)
    ]
    if not vals:
        return {"sample_count": 0}
    return {
        "sample_count": len(vals),
        "mean": fmean(vals),
        "p05": _quantile(vals, 0.05),
        "p25": _quantile(vals, 0.25),
        "p50": _quantile(vals, 0.50),
        "p75": _quantile(vals, 0.75),
        "p95": _quantile(vals, 0.95),
        "minimum": min(vals),
        "maximum": max(vals),
    }


def _probability_up(rows: Sequence[ForecastHistoryRow]) -> float | None:
    vals = [
        row.forward_return
        for row in rows
        if row.forward_return is not None and isfinite(row.forward_return)
    ]
    if not vals:
        return None
    return sum(1 for value in vals if value > 0.0) / len(vals)


def _extract_history(context: DecisionContext) -> Sequence[ForecastHistoryRow]:
    raw = context.feature_snapshot.get(FORECAST_HISTORY_KEY)
    if raw is None:
        raise ForecastHistoryError(
            f"context.feature_snapshot must contain {FORECAST_HISTORY_KEY!r}"
        )
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes, bytearray)):
        raise ForecastHistoryError(f"{FORECAST_HISTORY_KEY} must be a sequence")
    return tuple(_normalize_history_row(row) for row in raw)


def _requested_horizon(context: DecisionContext, default_horizon_days: int) -> int:
    raw = context.metadata.get("forecast_horizon_days", default_horizon_days)
    try:
        horizon = int(raw)
    except (TypeError, ValueError) as exc:
        raise ForecastHistoryError(f"invalid forecast_horizon_days: {raw!r}") from exc
    if horizon <= 0:
        raise ForecastHistoryError("forecast_horizon_days must be positive")
    return horizon


@dataclass(frozen=True)
class ChronologySafeEmpiricalForecastingEngine:
    """State-conditioned empirical baseline Forecasting engine.

    This engine intentionally contains no strategy-selection logic. It estimates
    forward payoff drivers from completed historical target windows.

    Conditioning hierarchy:
      1. symbol + regime + horizon
      2. symbol + horizon
      3. regime + horizon
      4. global + horizon

    The narrowest cohort meeting `minimum_sample_count` is used. If none meets the
    threshold, the largest available chronology-safe cohort is used and confidence
    remains explicitly low in provenance/auxiliary metadata.
    """

    default_horizon_days: int = 20
    minimum_sample_count: int = 30

    def _eligible_rows(
        self,
        context: DecisionContext,
        state: MarketState,
    ) -> tuple[Sequence[ForecastHistoryRow], str, int]:
        history = _extract_history(context)
        horizon = _requested_horizon(context, self.default_horizon_days)

        decision_key = _aware_key(context.as_of)
        completed = tuple(
            row
            for row in history
            if row.horizon_days == horizon
            and _aware_key(row.feature_as_of) <= decision_key
            and _aware_key(row.target_end) < decision_key
        )

        symbol = context.symbol.strip().upper()
        regime = state.regime.strip() if isinstance(state.regime, str) and state.regime.strip() else None

        cohorts = [
            (
                "symbol_regime",
                tuple(
                    row
                    for row in completed
                    if row.symbol == symbol and regime is not None and row.regime == regime
                ),
            ),
            ("symbol", tuple(row for row in completed if row.symbol == symbol)),
            (
                "regime",
                tuple(row for row in completed if regime is not None and row.regime == regime),
            ),
            ("global", completed),
        ]

        for name, rows in cohorts:
            if len(rows) >= self.minimum_sample_count:
                return rows, name, horizon

        nonempty = [(name, rows) for name, rows in cohorts if rows]
        if not nonempty:
            return (), "none", horizon

        # Preserve conditioning preference on equal sample counts.
        name, rows = max(nonempty, key=lambda item: len(item[1]))
        return rows, f"{name}_below_minimum", horizon

    def forecast(self, context: DecisionContext, state: MarketState) -> ForecastBundle:
        rows, cohort, horizon = self._eligible_rows(context, state)
        distribution = _return_distribution(rows)
        sample_count = int(distribution.get("sample_count", 0))

        return ForecastBundle(
            as_of=context.as_of,
            symbol=context.symbol,
            expected_return=_mean(rows, "forward_return"),
            probability_up=_probability_up(rows),
            expected_absolute_move=_mean(rows, "forward_absolute_move"),
            realized_volatility=_mean(rows, "forward_realized_volatility"),
            implied_volatility_change=_mean(rows, "forward_implied_volatility_change"),
            iv_realized_spread=_mean(rows, "forward_iv_realized_spread"),
            skew_forecast=_mean(rows, "forward_skew"),
            term_structure_forecast=_mean(rows, "forward_term_structure"),
            downside_tail=(
                _quantile(
                    [
                        row.forward_return
                        for row in rows
                        if row.forward_return is not None
                    ],
                    0.05,
                )
                if rows
                else None
            ),
            upside_tail=(
                _quantile(
                    [
                        row.forward_return
                        for row in rows
                        if row.forward_return is not None
                    ],
                    0.95,
                )
                if rows
                else None
            ),
            drawdown_before_upside=_mean(rows, "forward_drawdown_before_upside"),
            timing={
                "horizon_days": horizon,
                "forecast_basis": "completed_historical_target_windows",
            },
            distribution=distribution,
            auxiliary={
                "conditioning_cohort": cohort,
                "sample_count": sample_count,
                "minimum_sample_count": self.minimum_sample_count,
                "minimum_sample_met": sample_count >= self.minimum_sample_count,
                "state_regime": state.regime,
            },
            provenance={
                "engine": "ChronologySafeEmpiricalForecastingEngine",
                "engine_version": "1.4.1",
                "chronology_rule": "target_end_strictly_before_decision_as_of",
                "strategy_selection_used": False,
                "outcome_filter_used": False,
            },
        )
