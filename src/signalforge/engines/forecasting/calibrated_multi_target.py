from __future__ import annotations

import bisect
import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

from signalforge.decision_architecture.contracts import (
    DecisionContext,
    ForecastBundle,
    MarketState,
)


TARGET_TO_HISTORY = {
    "expected_return": "forward_return",
    "expected_absolute_move": "forward_absolute_move",
    "realized_volatility": "forward_realized_volatility",
    "implied_volatility_change": "forward_implied_volatility_change",
    "iv_realized_spread": "forward_iv_realized_spread",
    "skew_forecast": "forward_skew",
    "term_structure_forecast": "forward_term_structure",
    "drawdown_before_upside": "forward_drawdown_before_upside",
}
ALL_TARGETS = ("probability_up",) + tuple(TARGET_TO_HISTORY)


class CalibratedForecastError(ValueError):
    pass


def _parse_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.max.time())
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _finite(value: Any) -> float | None:
    if value is None:
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _quantile(values: Sequence[float], q: float) -> float | None:
    vals = sorted(v for v in values if math.isfinite(v))
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    pos = (len(vals) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    frac = pos - lo
    return vals[lo] * (1.0 - frac) + vals[hi] * frac


@dataclass(frozen=True)
class _HistoryRow:
    symbol: str
    regime: str | None
    horizon: int
    feature_dt: datetime
    target_dt: datetime
    values: Mapping[str, float | None]


def _row_values(raw: Mapping[str, Any]) -> dict[str, float | None]:
    result = {}
    ret = _finite(raw.get("forward_return"))
    result["probability_up"] = None if ret is None else (1.0 if ret > 0 else 0.0)
    for target, source in TARGET_TO_HISTORY.items():
        result[target] = _finite(raw.get(source))
    return result


@dataclass(frozen=True)
class TargetSummary:
    n: int
    mean: float | None


@dataclass(frozen=True)
class CohortSummaries:
    global_: Mapping[str, TargetSummary]
    symbol: Mapping[str, TargetSummary]
    regime: Mapping[str, TargetSummary]
    symbol_regime: Mapping[str, TargetSummary]
    global_returns: Sequence[float]
    max_target_dt: datetime | None


class ChronologySafeForecastHistoryStore:
    """Indexed history provider owned by Forecasting.

    All public summaries enforce target_end < decision as_of.
    """

    def __init__(self, rows: Sequence[_HistoryRow]):
        self._global = defaultdict(list)
        self._symbol = defaultdict(list)
        self._regime = defaultdict(list)
        self._symbol_regime = defaultdict(list)
        self._symbols = set()

        for row in rows:
            self._symbols.add(row.symbol)
            self._global[row.horizon].append(row)
            self._symbol[(row.symbol, row.horizon)].append(row)
            if row.regime:
                self._regime[(row.regime, row.horizon)].append(row)
                self._symbol_regime[(row.symbol, row.regime, row.horizon)].append(row)

        self._target_keys = {}
        for kind, mapping in (
            ("global", self._global),
            ("symbol", self._symbol),
            ("regime", self._regime),
            ("symbol_regime", self._symbol_regime),
        ):
            for key, values in mapping.items():
                values.sort(key=lambda r: r.target_dt)
                self._target_keys[(kind, key)] = [r.target_dt for r in values]

    @classmethod
    def from_jsonl(cls, path: str | Path) -> "ChronologySafeForecastHistoryStore":
        rows = []
        with Path(path).open("r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                try:
                    raw = json.loads(line)
                except Exception:
                    continue
                if not isinstance(raw, Mapping):
                    continue
                try:
                    rows.append(_HistoryRow(
                        symbol=str(raw["symbol"]).strip().upper(),
                        regime=(
                            str(raw.get("regime"))
                            if raw.get("regime") not in (None, "")
                            else None
                        ),
                        horizon=int(raw["horizon_days"]),
                        feature_dt=_parse_dt(raw["feature_as_of"]),
                        target_dt=_parse_dt(raw["target_end"]),
                        values=_row_values(raw),
                    ))
                except Exception:
                    continue
        if not rows:
            raise CalibratedForecastError(f"No usable forecast history rows in {path}")
        return cls(rows)

    @property
    def symbols(self) -> tuple[str, ...]:
        return tuple(sorted(self._symbols))

    def _completed(self, kind: str, key: Any, as_of: datetime) -> Sequence[_HistoryRow]:
        mapping = {
            "global": self._global,
            "symbol": self._symbol,
            "regime": self._regime,
            "symbol_regime": self._symbol_regime,
        }[kind]
        rows = mapping.get(key, ())
        if not rows:
            return ()
        targets = self._target_keys[(kind, key)]
        stop = bisect.bisect_left(targets, as_of)
        return rows[:stop]

    @staticmethod
    def _summarize(rows: Sequence[_HistoryRow]) -> Mapping[str, TargetSummary]:
        sums = Counter()
        counts = Counter()
        for row in rows:
            for target, value in row.values.items():
                if value is not None:
                    sums[target] += value
                    counts[target] += 1
        return {
            target: TargetSummary(
                n=int(counts[target]),
                mean=(
                    float(sums[target]) / counts[target]
                    if counts[target] else None
                ),
            )
            for target in ALL_TARGETS
        }

    def summaries(
        self,
        *,
        as_of: datetime,
        symbol: str,
        regime: str | None,
        horizon: int,
    ) -> CohortSummaries:
        symbol = symbol.strip().upper()
        global_rows = self._completed("global", horizon, as_of)
        symbol_rows = self._completed("symbol", (symbol, horizon), as_of)
        regime_rows = (
            self._completed("regime", (regime, horizon), as_of) if regime else ()
        )
        state_rows = (
            self._completed(
                "symbol_regime", (symbol, regime, horizon), as_of
            ) if regime else ()
        )

        returns = [
            row.values["expected_return"]
            for row in global_rows
            if row.values["expected_return"] is not None
        ]
        max_target = (
            global_rows[-1].target_dt if global_rows else None
        )

        return CohortSummaries(
            global_=self._summarize(global_rows),
            symbol=self._summarize(symbol_rows),
            regime=self._summarize(regime_rows),
            symbol_regime=self._summarize(state_rows),
            global_returns=tuple(float(v) for v in returns),
            max_target_dt=max_target,
        )


def _blend(child: TargetSummary, prior: TargetSummary, k: float) -> TargetSummary:
    if prior.mean is None:
        return child
    if child.mean is None or child.n <= 0:
        return TargetSummary(0, prior.mean)
    w = child.n / (child.n + k)
    return TargetSummary(
        child.n,
        w * child.mean + (1.0 - w) * prior.mean,
    )


def _policy_value(
    policy: str,
    target: str,
    cohorts: CohortSummaries,
    minimum_samples: int = 30,
) -> tuple[float | None, Mapping[str, Any]]:
    g = cohorts.global_[target]
    s = cohorts.symbol[target]
    r = cohorts.regime[target]
    sr = cohorts.symbol_regime[target]

    if policy == "global":
        return g.mean, {"source": "global", "n": g.n}

    if policy == "symbol_or_global":
        chosen = s if s.n >= minimum_samples and s.mean is not None else g
        source = "symbol" if chosen is s else "global"
        return chosen.mean, {"source": source, "n": chosen.n}

    if policy == "regime_or_global":
        chosen = r if r.n >= minimum_samples and r.mean is not None else g
        source = "regime" if chosen is r else "global"
        return chosen.mean, {"source": source, "n": chosen.n}

    if policy == "hierarchical30":
        if sr.n >= minimum_samples and sr.mean is not None:
            return sr.mean, {"source": "symbol_regime", "n": sr.n}
        if s.n >= minimum_samples and s.mean is not None:
            return s.mean, {"source": "symbol", "n": s.n}
        if r.n >= minimum_samples and r.mean is not None:
            return r.mean, {"source": "regime", "n": r.n}
        return g.mean, {"source": "global", "n": g.n}

    if policy.startswith("shrink_symbol_k"):
        k = float(policy.rsplit("k", 1)[1])
        result = _blend(s, g, k)
        return result.mean, {
            "source": "shrink_symbol_global",
            "child_n": s.n,
            "global_n": g.n,
            "k": k,
        }

    if policy.startswith("shrink_state_k"):
        k = float(policy.rsplit("k", 1)[1])
        symbol_prior = _blend(s, g, k)
        state_prior = _blend(sr, symbol_prior, k)
        return state_prior.mean, {
            "source": "shrink_symbol_regime_symbol_global",
            "state_n": sr.n,
            "symbol_n": s.n,
            "global_n": g.n,
            "k": k,
        }

    raise CalibratedForecastError(f"Unsupported calibrated policy: {policy}")


class CalibratedMultiTargetForecastingEngine:
    """Frozen target-specific Forecasting engine selected by v1.4.7 holdout."""

    def __init__(
        self,
        history_store: ChronologySafeForecastHistoryStore,
        model_map: Mapping[str, str],
        *,
        default_horizon_days: int = 20,
    ):
        self.history_store = history_store
        self.model_map = dict(model_map)
        self.default_horizon_days = int(default_horizon_days)

    @classmethod
    def from_frozen_files(
        cls,
        history_path: str | Path,
        model_map_path: str | Path,
    ) -> "CalibratedMultiTargetForecastingEngine":
        store = ChronologySafeForecastHistoryStore.from_jsonl(history_path)
        obj = json.loads(Path(model_map_path).read_text(encoding="utf-8"))
        model_map = obj.get("model_map")
        if not isinstance(model_map, Mapping):
            raise CalibratedForecastError("Frozen model-map JSON lacks model_map")
        return cls(store, model_map)

    def _horizon(self, context: DecisionContext) -> int:
        raw = context.metadata.get(
            "forecast_horizon_days", self.default_horizon_days
        )
        horizon = int(raw)
        if horizon <= 0:
            raise CalibratedForecastError("forecast horizon must be positive")
        return horizon

    def forecast(
        self,
        context: DecisionContext,
        state: MarketState,
    ) -> ForecastBundle:
        horizon = self._horizon(context)
        symbol = context.symbol.strip().upper()
        regime = state.regime if isinstance(state.regime, str) and state.regime else None

        cohorts = self.history_store.summaries(
            as_of=context.as_of,
            symbol=symbol,
            regime=regime,
            horizon=horizon,
        )
        if cohorts.global_["expected_return"].n == 0:
            raise CalibratedForecastError(
                f"No completed Forecasting history for horizon={horizon} as_of={context.as_of}"
            )
        if cohorts.max_target_dt is not None and not cohorts.max_target_dt < context.as_of:
            raise CalibratedForecastError(
                "Chronology violation: history target_end is not strictly before decision as_of"
            )

        values = {}
        diagnostics = {}
        for target in ALL_TARGETS:
            key = f"{target}:{horizon}"
            policy = self.model_map.get(key)
            if policy is None:
                raise CalibratedForecastError(f"Frozen model map missing {key}")
            value, detail = _policy_value(policy, target, cohorts)
            values[target] = value
            diagnostics[target] = {
                "policy": policy,
                **detail,
            }

        downside = _quantile(cohorts.global_returns, 0.05)
        upside = _quantile(cohorts.global_returns, 0.95)
        return_mean = values["expected_return"]

        return ForecastBundle(
            as_of=context.as_of,
            symbol=context.symbol,
            expected_return=return_mean,
            probability_up=values["probability_up"],
            expected_absolute_move=values["expected_absolute_move"],
            realized_volatility=values["realized_volatility"],
            implied_volatility_change=values["implied_volatility_change"],
            iv_realized_spread=values["iv_realized_spread"],
            skew_forecast=values["skew_forecast"],
            term_structure_forecast=values["term_structure_forecast"],
            downside_tail=downside,
            upside_tail=upside,
            drawdown_before_upside=values["drawdown_before_upside"],
            timing={
                "horizon_days": horizon,
                "forecast_basis": "calibrated_target_specific_empirical",
            },
            distribution={
                "mean": return_mean,
                "p05": downside,
                "p95": upside,
                "sample_count": cohorts.global_["expected_return"].n,
            },
            auxiliary={
                "model_map_version": "1.4.7",
                "engine_freeze_version": "1.4.8",
                "target_diagnostics": diagnostics,
                "state_regime": regime,
            },
            provenance={
                "engine": "CalibratedMultiTargetForecastingEngine",
                "engine_version": "1.4.8",
                "selection_evidence": "v1.4.7 development/holdout target-specific refinement",
                "chronology_rule": "target_end_strictly_before_decision_as_of",
                "strategy_selection_used": False,
                "expected_return_policy": "global_all_horizons",
                "tail_policy": "global_completed_history_quantiles",
            },
        )
