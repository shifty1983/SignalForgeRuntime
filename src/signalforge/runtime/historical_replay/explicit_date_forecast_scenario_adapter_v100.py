from __future__ import annotations

"""Explicit-date historical binding for the production scenario mathematics.

This adapter changes only source/date binding.  Scenario construction and path
mathematics remain owned by forecast_conditioned_scenarios_v100.
"""

from dataclasses import dataclass
import math
from typing import Any, Mapping

from signalforge.engines.valuation import forecast_conditioned_scenarios_v100 as _core
from signalforge.engines.valuation import production_forecast_conditioned_scenarios_v100 as _prospective


ADAPTER_ID = "signalforge_explicit_date_historical_forecast_scenario_adapter_v100"
ADAPTER_VERSION = "1.0.0"


class HistoricalScenarioContractError(ValueError):
    pass


@dataclass(frozen=True)
class ExplicitDateHistoricalScenarioRequest:
    decision_date: str
    forecast_row: Mapping[str, Any]

    def validate(self) -> None:
        if not str(self.decision_date).strip():
            raise HistoricalScenarioContractError("decision_date is required")
        if not isinstance(self.forecast_row, Mapping):
            raise HistoricalScenarioContractError("forecast_row must be a mapping")
        row_date = str(self.forecast_row.get("decision_date", "")).strip()
        if row_date != str(self.decision_date):
            raise HistoricalScenarioContractError(
                f"forecast decision_date mismatch: {row_date} != {self.decision_date}"
            )


def _get_path(row: Mapping[str, Any], path: str) -> Any:
    cur: Any = row
    for key in path.split("."):
        if not isinstance(cur, Mapping) or key not in cur:
            raise HistoricalScenarioContractError(
                f"bound Forecast path missing at {key!r}: {path}"
            )
        cur = cur[key]
    return cur


def _finite_float(row: Mapping[str, Any], name: str) -> float:
    value = float(_get_path(row, _prospective.BOUND_FORECAST_FIELD_PATHS[name]))
    if not math.isfinite(value):
        raise HistoricalScenarioContractError(f"{name} must be finite")
    return value


def build_scenario_input(request: ExplicitDateHistoricalScenarioRequest):
    request.validate()
    row = request.forecast_row
    symbol = str(_get_path(row, _prospective.BOUND_FORECAST_FIELD_PATHS["symbol"])).strip()
    horizon_days = int(_get_path(row, _prospective.BOUND_FORECAST_FIELD_PATHS["horizon_days"]))
    probability_up = _finite_float(row, "probability_up")
    if not symbol:
        raise HistoricalScenarioContractError("symbol is required")
    if horizon_days <= 0:
        raise HistoricalScenarioContractError("horizon_days must be positive")
    if not 0.0 <= probability_up <= 1.0:
        raise HistoricalScenarioContractError("probability_up must be in [0,1]")
    forecast_obj = _get_path(row, "forecast")
    distribution = forecast_obj.get("distribution") if isinstance(forecast_obj, Mapping) else None
    central_return = float(distribution["p50"] if isinstance(distribution, Mapping) and distribution.get("p50") is not None else forecast_obj["expected_return"])
    return _core.ForecastScenarioInput(
        symbol=symbol,
        horizon_days=horizon_days,
        probability_up=probability_up,
        expected_return=_finite_float(row, "expected_return"),
        expected_absolute_move=_finite_float(row, "expected_absolute_move"),
        realized_volatility=_finite_float(row, "realized_volatility"),
        implied_volatility_change=_finite_float(row, "implied_volatility_change"),
        iv_realized_spread=_finite_float(row, "iv_realized_spread"),
        skew_forecast=(None if _get_path(row, "forecast.skew_forecast") is None else _finite_float(row, "skew_forecast")),
        term_structure_forecast=_finite_float(row, "term_structure_forecast"),
        upside_tail=_finite_float(row, "upside_tail") - central_return,
        downside_tail=_finite_float(row, "downside_tail") - central_return,
        drawdown_before_upside=_finite_float(row, "drawdown_before_upside"),
    )


def build_distribution(request: ExplicitDateHistoricalScenarioRequest):
    return _core.build_distribution(build_scenario_input(request))


def build_path(request, distribution, node, *, event_days):
    return _core.build_path(
        build_scenario_input(request), distribution, node, event_days=event_days
    )


LOCKED_BOUNDARIES = {
    "same_production_scenario_core": True,
    "prospective_adapter_mutated": False,
    "scenario_mathematics_added": False,
    "explicit_decision_date_required": True,
    "forecast_row_date_parity_required": True,
    "data_access_owned_by_adapter": False,
    "current_alpaca_input_allowed": False,
    "backtest_scenario_implementation_allowed": False,
    "structure_valuation_executed": False,
}
