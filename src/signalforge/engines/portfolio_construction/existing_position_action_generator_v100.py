from __future__ import annotations

"""Prospective incumbent-action candidate generation.

This module owns action semantics and transition representation only. Forecast-
conditioned valuation and Execution/Fill mathematics remain delegated to the
accepted production contracts supplied by callers.
"""

from collections.abc import Callable, Iterable, Mapping
import hashlib
import json
import math
from typing import Any

from signalforge.engines.execution.marketable_quoted_execution_cost_v100 import (
    structure_marketable_quote_cost,
)
from signalforge.engines.execution.probabilistic_execution_structural_prior_v100 import (
    ReferenceSurface,
    structure_execution_prior,
)
from signalforge.engines.execution.execution_cost_dollarization_v101 import (
    dollarize_execution_costs,
    verified_contract_multiplier,
)
from signalforge.engines.portfolio_construction.current_incumbent_position_source_v100 import (
    validate_snapshot,
)

MODEL_ID = "signalforge_existing_position_action_generator_v100"
MODEL_VERSION = "1.0.0"
SUPPORTED_ACTIONS = (
    "HOLD",
    "CLOSE",
    "REDUCE",
    "ROLL",
    "DEFEND",
    "RESTRUCTURE",
    "REPLACE",
)


class ExistingPositionActionGenerationError(ValueError):
    pass


def _finite(value: Any, field: str) -> float:
    try:
        result = float(value)
    except Exception as exc:
        raise ExistingPositionActionGenerationError(f"{field}_not_finite") from exc
    if not math.isfinite(result):
        raise ExistingPositionActionGenerationError(f"{field}_not_finite")
    return result


def _canonical(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _canonical(value[key]) for key in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    return value


def _fingerprint(value: Any) -> str:
    payload = json.dumps(_canonical(value), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _close_action(side: str) -> str:
    normalized = str(side).strip().upper()
    if normalized == "LONG":
        return "SELL"
    if normalized == "SHORT":
        return "BUY"
    raise ExistingPositionActionGenerationError(f"unsupported_leg_side:{side}")


def _open_action(side: str) -> str:
    normalized = str(side).strip().upper()
    if normalized == "LONG":
        return "BUY"
    if normalized == "SHORT":
        return "SELL"
    raise ExistingPositionActionGenerationError(f"unsupported_leg_side:{side}")


def _normalized_legs(legs: Iterable[Mapping[str, Any]], quantity: float) -> list[dict[str, Any]]:
    result = []
    for index, leg in enumerate(legs):
        side = str(leg["side"]).strip().upper()
        ratio = _finite(leg["structure_leg_quantity"], f"legs[{index}].structure_leg_quantity")
        if ratio <= 0.0:
            raise ExistingPositionActionGenerationError("structure_leg_quantity_must_be_positive")
        result.append({
            "leg_index": index,
            "contract_identifier": str(leg["contract_identifier"]),
            "side": side,
            "structure_leg_quantity": ratio,
            "current_contract_quantity": quantity * ratio,
        })
    if not result:
        raise ExistingPositionActionGenerationError("legs_required")
    return result


def _quote_for(quote_map: Mapping[str, Mapping[str, Any]], contract_id: str) -> Mapping[str, Any]:
    quote = quote_map.get(contract_id)
    if quote is None:
        raise ExistingPositionActionGenerationError(f"market_quote_missing:{contract_id}")
    for field in ("decision_bid", "decision_ask", "decision_mid"):
        value = _finite(quote.get(field), field)
        if value < 0.0:
            raise ExistingPositionActionGenerationError(f"{field}_negative:{contract_id}")
    if _finite(quote["decision_ask"], "decision_ask") < _finite(quote["decision_bid"], "decision_bid"):
        raise ExistingPositionActionGenerationError(f"crossed_quote:{contract_id}")
    return quote


def _liquidation_value(legs: Iterable[Mapping[str, Any]], quote_map: Mapping[str, Mapping[str, Any]], multiplier_authority_by_contract: Mapping[str, Any] | None) -> float | None:
    total = 0.0
    for leg in legs:
        contract_id = str(leg["contract_identifier"])
        quote = _quote_for(quote_map, contract_id)
        multiplier, _ = verified_contract_multiplier(
            contract_id,
            (multiplier_authority_by_contract or {}).get(contract_id),
        )
        if multiplier is None:
            return None
        quantity = _finite(leg["current_contract_quantity"], "current_contract_quantity")
        side = str(leg["side"]).upper()
        executable = quote["decision_bid"] if side == "LONG" else quote["decision_ask"]
        total += (executable if side == "LONG" else -executable) * quantity * multiplier
    return total


def _components(
    close_legs: Iterable[Mapping[str, Any]],
    open_legs: Iterable[Mapping[str, Any]],
    quote_map: Mapping[str, Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    close_components = []
    for leg in close_legs:
        contract_id = str(leg["contract_identifier"])
        quote = _quote_for(quote_map, contract_id)
        close_components.append({
            "component_type": "CLOSE",
            "contract_identifier": contract_id,
            "action": _close_action(str(leg["side"])),
            "quantity": float(leg["current_contract_quantity"]),
            "structure_leg_quantity": float(leg["structure_leg_quantity"]),
            "bid": float(quote["decision_bid"]),
            "ask": float(quote["decision_ask"]),
            "mid": float(quote["decision_mid"]),
        })
    open_components = []
    for leg in open_legs:
        contract_id = str(leg["contract_identifier"])
        quote = _quote_for(quote_map, contract_id)
        ratio = _finite(leg["structure_leg_quantity"], "structure_leg_quantity")
        quantity = _finite(leg.get("structure_quantity", 1.0), "structure_quantity") * ratio
        open_components.append({
            "component_type": "OPEN",
            "contract_identifier": contract_id,
            "action": _open_action(str(leg["side"])),
            "quantity": quantity,
            "structure_leg_quantity": ratio,
            "bid": float(quote["decision_bid"]),
            "ask": float(quote["decision_ask"]),
            "mid": float(quote["decision_mid"]),
        })
    return close_components, open_components


def _execution_fields(
    components: list[dict[str, Any]],
    reference: ReferenceSurface,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if not components:
        return {
            "marketable_quote_cost": 0.0,
            "marketable_quote_cost_detail": {"marketable_quote_cost": 0.0, "leg_detail": []},
            "structural_execution_prior": None,
            "model_class": "NO_EXECUTION_COMPONENTS_HOLD",
        }, None
    marketable = structure_marketable_quote_cost(components)
    structural = structure_execution_prior(
        [
            {
                "bid": component["bid"],
                "ask": component["ask"],
                "mid": component["mid"],
                "volume": component.get("volume", 0.0),
                "open_interest": component.get("open_interest", 0.0),
                "structure_leg_quantity": component["quantity"],
            }
            for component in components
        ],
        reference=reference,
        allocated_structure_quantity=1.0,
    )
    return {
        "marketable_quote_cost": float(marketable["marketable_quote_cost"]),
        "marketable_quote_cost_detail": marketable,
        "structural_execution_prior": structural,
        "model_class": "STRUCTURAL_PRIOR_NOT_EMPIRICALLY_CALIBRATED",
    }, structural


def _action_key(decision_date: str, position_id: str, action_type: str, target_key: str | None, components: Mapping[str, Any], horizon: int) -> str:
    transition_fingerprint = _fingerprint(components)
    return "|".join((decision_date, position_id, action_type, target_key or "NONE", transition_fingerprint, str(horizon)))


def generate_existing_position_actions(
    *,
    incumbent_snapshot: Mapping[str, Any],
    decision_date: str,
    market_quotes: Mapping[str, Mapping[str, Any]],
    forecast_horizon: int,
    forecast_conditioned_value: Callable[[Mapping[str, Any], str, int], Mapping[str, Any]],
    reference_surface: ReferenceSurface,
    transition_targets: Mapping[str, Iterable[Mapping[str, Any]]] | None = None,
    multiplier_authority_by_contract: Mapping[str, Any] | None = None,
    multiplier: float | None = None,
) -> dict[str, Any]:
    """Generate unsorted incumbent action candidates for one forward horizon.

    ``forecast_conditioned_value`` is the production valuation boundary. It
    receives an action descriptor and must return forecast metrics including
    ``expected_pnl``, ``p05_pnl``, and ``probability_profit``. This engine does
    not rank or select returned candidates.
    """
    if not str(decision_date).strip():
        raise ExistingPositionActionGenerationError("decision_date_required")
    if int(forecast_horizon) <= 0:
        raise ExistingPositionActionGenerationError("forecast_horizon_must_be_positive")
    if multiplier is not None:
        raise ExistingPositionActionGenerationError("scalar_multiplier_is_not_contract_authority")
    snapshot = validate_snapshot(incumbent_snapshot)
    positions = snapshot["positions"]
    if snapshot.get("decision_date") not in (None, decision_date):
        raise ExistingPositionActionGenerationError("incumbent_snapshot_wrong_decision_date")
    if not positions:
        return {
            "model_id": MODEL_ID,
            "model_version": MODEL_VERSION,
            "decision_date": decision_date,
            "forecast_horizon": int(forecast_horizon),
            "incumbent_count": 0,
            "incumbent_action_count": 0,
            "fabricated_incumbent_action_count": 0,
            "actions": [],
            "current_alpaca_state_used": False,
            "ranking_executed": False,
            "portfolio_optimization_executed": False,
            "order_generation_executed": False,
        }

    actions: list[dict[str, Any]] = []
    transition_targets = transition_targets or {}
    for position in positions:
        position_id = str(position["position_id"])
        quantity = _finite(position["structure_quantity"], "structure_quantity")
        legs = _normalized_legs(position["legs"], quantity)
        liquidation_value = _liquidation_value(legs, market_quotes, multiplier_authority_by_contract)
        action_specs: list[tuple[str, str | None, list[Mapping[str, Any]], list[Mapping[str, Any]], float]] = [
            ("HOLD", None, [], [], quantity),
            ("CLOSE", None, legs, [], 0.0),
        ]
        if quantity > 1.0:
            residual = quantity - 1.0
            action_specs.append(("REDUCE", None, [{**leg, "current_contract_quantity": 1.0 * float(leg["structure_leg_quantity"])} for leg in legs], [], residual))
        for action_type in ("ROLL", "DEFEND", "RESTRUCTURE", "REPLACE"):
            for target in transition_targets.get(position_id, ()):
                target_key = str(target["target_candidate_key"])
                target_legs = [dict(leg, structure_quantity=target.get("structure_quantity", quantity)) for leg in target["legs"]]
                action_specs.append((action_type, target_key, legs, target_legs, quantity))

        for action_type, target_key, close_legs, open_legs, residual_quantity in action_specs:
            close_components, open_components = _components(close_legs, open_legs, market_quotes)
            components = {"close": close_components, "open": open_components}
            execution, structural = _execution_fields(close_components + open_components, reference_surface)
            all_components = close_components + open_components
            if not all_components:
                dollarized = {
                    "status": "VERIFIED_DOLLARS",
                    "marketable_quote_cost_status": "VERIFIED_DOLLARS",
                    "marketable_quote_cost_dollars": 0.0,
                    "structural_costs": {
                        "status": "VERIFIED_DOLLARS",
                        "expected_entry_slippage_dollars": 0.0,
                        "expected_legging_cost_proxy_dollars": 0.0,
                    },
                    "fee_status": "NOT_MODELED_NO_AUTHORIZED_FEE_INPUT",
                    "transaction_fees_dollars": None,
                    "per_leg": [],
                    "unresolved_contract_identifiers": [],
                }
            else:
                dollarized = dollarize_execution_costs(
                    candidate_legs=[{
                        "contract_id": c["contract_identifier"],
                        "side": "long" if c["action"] == "BUY" else "short",
                        "quantity": c["quantity"],
                    } for c in all_components],
                    marketable_quote_cost=execution["marketable_quote_cost_detail"],
                    structural_execution_prior=structural,
                    multiplier_authority_by_contract=multiplier_authority_by_contract,
                )
            descriptor = {
                "action_type": action_type,
                "source_position_id": position_id,
                "target_candidate_key": target_key,
                "decision_date": decision_date,
                "forecast_horizon": int(forecast_horizon),
                "transition_components": components,
                "current_executable_liquidation_value": liquidation_value,
                "residual_structure_quantity": residual_quantity,
            }
            valuation = dict(forecast_conditioned_value(descriptor, decision_date, int(forecast_horizon)))
            for field in ("expected_pnl", "p05_pnl", "probability_profit"):
                if field not in valuation:
                    raise ExistingPositionActionGenerationError(f"forecast_conditioned_value_missing:{field}")
                _finite(valuation[field], field)
            adjusted_expected = (
                float(valuation["expected_pnl"]) - float(dollarized["marketable_quote_cost_dollars"])
                if dollarized.get("marketable_quote_cost_dollars") is not None else None
            )
            adjusted_p05 = (
                float(valuation["p05_pnl"]) - float(dollarized["marketable_quote_cost_dollars"])
                if dollarized.get("marketable_quote_cost_dollars") is not None else None
            )
            structural_dollars = dollarized.get("structural_costs") or {}
            expected_attempt = None
            if (
                structural is None
                and not all_components
                and adjusted_expected is not None
            ):
                expected_attempt = adjusted_expected
            elif (
                structural is not None
                and structural_dollars.get("status") == "VERIFIED_DOLLARS"
                and adjusted_expected is not None
            ):
                expected_attempt = (
                    float(structural["structure_full_fill_probability_independence_prior"]) * adjusted_expected
                    - float(structural_dollars["expected_legging_cost_proxy_dollars"])
                )
            descriptor["action_key"] = _action_key(decision_date, position_id, action_type, target_key, components, int(forecast_horizon))
            descriptor["forecast_conditioned_value"] = valuation
            descriptor["marketable_quote_cost"] = execution["marketable_quote_cost"]
            descriptor["marketable_quote_cost_unit"] = "OPTION_PREMIUM_POINTS_TIMES_CONTRACTS"
            descriptor["marketable_quote_cost_dollars"] = dollarized.get("marketable_quote_cost_dollars")
            descriptor["execution_cost_dollarization"] = dollarized
            descriptor["structural_execution_prior"] = execution["structural_execution_prior"]
            descriptor["adjusted_expected_pnl"] = adjusted_expected
            descriptor["adjusted_p05_pnl"] = adjusted_p05
            descriptor["expected_attempt_pnl_after_modeled_execution"] = expected_attempt
            descriptor["expected_attempt_cost_status"] = "VERIFIED_DOLLARS" if expected_attempt is not None else "UNVALUED_MULTIPLIER_OR_STRUCTURAL_COST_AUTHORITY"
            descriptor["current_executable_liquidation_value_status"] = "VERIFIED_DOLLARS" if liquidation_value is not None else "UNVALUED_MULTIPLIER_AUTHORITY"
            descriptor["model_class"] = execution["model_class"]
            descriptor["provenance"] = {
                "incumbent_snapshot_id": snapshot["snapshot_id"],
                "incumbent_source_system": snapshot["source_system"],
                "current_alpaca_state_used": False,
                "historical_expectancy_used_for_selection": False,
                "sfe_used_for_selection": False,
                "portfolio_optimization_executed": False,
                "order_generation_executed": False,
            }
            actions.append(descriptor)

    keys = [action["action_key"] for action in actions]
    if len(keys) != len(set(keys)):
        raise ExistingPositionActionGenerationError("duplicate_action_key")
    return {
        "model_id": MODEL_ID,
        "model_version": MODEL_VERSION,
        "decision_date": decision_date,
        "forecast_horizon": int(forecast_horizon),
        "incumbent_count": len(positions),
        "incumbent_action_count": len(actions),
        "fabricated_incumbent_action_count": 0,
        "actions": actions,
        "current_alpaca_state_used": False,
        "ranking_executed": False,
        "portfolio_optimization_executed": False,
        "order_generation_executed": False,
    }
