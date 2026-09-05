from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping

from . import forecast_conditioned_scenarios_v100 as _scenario_core


ADAPTER_VERSION = "1.0.5"
BOUND_FORECAST_DECISION_DATE = "2026-08-27"
BOUND_FORECAST_SOURCE = r"C:\\Users\\02011715\\Documents\\SignalForgeRuntime\\artifacts\\current_run\\02_forecast\\02C_frozen_v148\\signalforge_calibrated_forecast_replay_v148.jsonl"
BOUND_FORECAST_SOURCE_SHA256 = "1258eaa0f5ad5dc6d3a48783a03b1ed14283dd484632e3684ca878244b33efff"

REQUIRED_FORECAST_FIELDS = (
    "symbol",
    "horizon_days",
    "probability_up",
    "expected_return",
    "expected_absolute_move",
    "realized_volatility",
    "implied_volatility_change",
    "iv_realized_spread",
    "skew_forecast",
    "term_structure_forecast",
    "upside_tail",
    "downside_tail",
    "drawdown_before_upside",
)

# Frozen v1.4.8 authoritative scenario payload.
# auxiliary.target_diagnostics is calibration/provenance metadata only.
BOUND_FORECAST_FIELD_PATHS = {
    "symbol": "symbol",
    "horizon_days": "horizon_days",
    "probability_up": "forecast.probability_up",
    "expected_return": "forecast.expected_return",
    "expected_absolute_move": "forecast.expected_absolute_move",
    "realized_volatility": "forecast.realized_volatility",
    "implied_volatility_change": "forecast.implied_volatility_change",
    "iv_realized_spread": "forecast.iv_realized_spread",
    "skew_forecast": "forecast.skew_forecast",
    "term_structure_forecast": "forecast.term_structure_forecast",
    "upside_tail": "forecast.upside_tail",
    "downside_tail": "forecast.downside_tail",
    "drawdown_before_upside": "forecast.drawdown_before_upside",
}

def _central_return(row: Mapping[str, Any]) -> float:
    distribution = _get_path(row, "forecast")
    if isinstance(distribution.get("distribution"), Mapping) and distribution["distribution"].get("p50") is not None:
        return float(distribution["distribution"]["p50"])
    return float(_get_path(row, "forecast.expected_return"))



class ProductionScenarioContractError(ValueError):
    pass


@dataclass(frozen=True)
class ProductionForecastScenarioRequest:
    decision_date: str
    forecast_row: Mapping[str, Any]

    def validate(self) -> None:
        if str(self.decision_date) != BOUND_FORECAST_DECISION_DATE:
            raise ProductionScenarioContractError(
                f"decision_date mismatch: {self.decision_date} != "
                f"{BOUND_FORECAST_DECISION_DATE}"
            )
        if not isinstance(self.forecast_row, Mapping):
            raise ProductionScenarioContractError(
                "forecast_row must be a mapping"
            )


def _get_path(row: Mapping[str, Any], path: str) -> Any:
    cur: Any = row
    for key in path.split("."):
        if not isinstance(cur, Mapping) or key not in cur:
            raise ProductionScenarioContractError(
                f"bound Forecast path missing at {key!r}: {path}"
            )
        cur = cur[key]
    return cur


def _finite_float(row: Mapping[str, Any], name: str) -> float:
    value = float(_get_path(row, BOUND_FORECAST_FIELD_PATHS[name]))
    if not math.isfinite(value):
        raise ProductionScenarioContractError(
            f"{name} must be finite"
        )
    return value


def build_scenario_input(
    request: ProductionForecastScenarioRequest,
):
    request.validate()
    row = request.forecast_row

    symbol = str(
        _get_path(row, BOUND_FORECAST_FIELD_PATHS["symbol"])
    ).strip()
    horizon_days = int(
        _get_path(row, BOUND_FORECAST_FIELD_PATHS["horizon_days"])
    )
    probability_up = _finite_float(row, "probability_up")

    if not symbol:
        raise ProductionScenarioContractError("symbol is required")
    if horizon_days <= 0:
        raise ProductionScenarioContractError(
            "horizon_days must be positive"
        )
    if not 0.0 <= probability_up <= 1.0:
        raise ProductionScenarioContractError(
            "probability_up must be in [0,1]"
        )

    return _scenario_core.ForecastScenarioInput(
        symbol=symbol,
        horizon_days=horizon_days,
        probability_up=probability_up,
        expected_return=_finite_float(row, "expected_return"),
        expected_absolute_move=_finite_float(
            row, "expected_absolute_move"
        ),
        realized_volatility=_finite_float(
            row, "realized_volatility"
        ),
        implied_volatility_change=_finite_float(
            row, "implied_volatility_change"
        ),
        iv_realized_spread=_finite_float(
            row, "iv_realized_spread"
        ),
        skew_forecast=(None if _get_path(row, "forecast.skew_forecast") is None else _finite_float(row, "skew_forecast")),
        term_structure_forecast=_finite_float(
            row, "term_structure_forecast"
        ),
        upside_tail=_finite_float(row, "upside_tail") - _central_return(row),
        downside_tail=_finite_float(row, "downside_tail") - _central_return(row),
        drawdown_before_upside=_finite_float(
            row, "drawdown_before_upside"
        ),
    )


def build_distribution(
    request: ProductionForecastScenarioRequest,
):
    return _scenario_core.build_distribution(
        build_scenario_input(request)
    )


def build_path(
    request: ProductionForecastScenarioRequest,
    distribution,
    node,
    *,
    event_days,
):
    return _scenario_core.build_path(
        build_scenario_input(request),
        distribution,
        node,
        event_days=event_days,
    )


LOCKED_PRODUCTION_BOUNDARIES = {
    "forecast_is_quantitative_authority": True,
    "frozen_v148_is_bound_source": True,
    "forecast_scalar_payload_is_scenario_authority": True,
    "auxiliary_target_diagnostics_role": "CALIBRATION_PROVENANCE_METADATA_ONLY",
    "auxiliary_target_diagnostics_is_numeric_authority": False,
    "opportunity_consumed_by_scenario_adapter": False,
    "strategy_family_eligibility_consumed": False,
    "historical_expectancy_consumed": False,
    "execution_fill_consumed": False,
    "portfolio_state_consumed": False,
    "scenario_adapter_owns_contract_specific_iv": False,
    "skew_forecast_is_contract_iv": False,
    "term_structure_forecast_is_contract_iv": False,
    "physical_surface_binding_deferred_to_structure_valuation": True,
    "scenario_core_mutated_by_adapter": False,
}
