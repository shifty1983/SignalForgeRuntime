from __future__ import annotations

"""Fail-closed conversion of option premium-point execution costs to USD.

The quote-cost and structural-prior engines intentionally remain in premium
price units.  This adapter converts each leg independently using the exact
contract authority supplied by the caller; it never assumes a multiplier.
"""

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from signalforge.engines.execution.probabilistic_execution_structural_prior_v100 import (
    DEFAULT_PRIOR,
)


MODEL_ID = "signalforge_execution_cost_dollarization_v101"
MODEL_VERSION = "1.0.0"
_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
_TOL = 1e-9


def _get(value: Any, key: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(key, default)
    return getattr(value, key, default)


def _number(value: Any, field: str) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field}_missing_or_invalid")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field}_missing_or_invalid") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field}_missing_or_invalid")
    return result


def verified_contract_multiplier(contract_id: str, record: Any) -> tuple[float | None, dict[str, Any]]:
    if record is None:
        return None, {"status": "UNRESOLVED", "reason": "EXACT_CONTRACT_AUTHORITY_MISSING"}
    multiplier = _number(_get(record, "multiplier"), "multiplier")
    if multiplier <= 0:
        return None, {"status": "UNRESOLVED", "reason": "MULTIPLIER_NOT_POSITIVE"}
    deliverable = str(_get(record, "deliverable_semantics", "") or "").strip()
    classification = str(_get(record, "standard_adjusted_classification", "") or "").strip()
    source = str(_get(record, "authority_source", "") or "").strip()
    digest = str(_get(record, "source_sha256", "") or "").strip()
    if not deliverable or not classification or not source or not _SHA256.fullmatch(digest):
        return None, {"status": "UNRESOLVED", "reason": "CONTRACT_SPECIFICATION_AUTHORITY_INCOMPLETE"}
    classification_upper = classification.upper()
    if any(token in classification_upper for token in ("UNRESOLVED", "UNKNOWN", "AMBIGUOUS", "MISSING", "UNVERIFIED")):
        return None, {"status": "UNRESOLVED", "reason": "ADJUSTED_DELIVERABLE_AUTHORITY_UNRESOLVED"}
    declared_id = str(_get(record, "contract_identifier", contract_id))
    if declared_id != contract_id:
        return None, {"status": "UNRESOLVED", "reason": "CONTRACT_AUTHORITY_IDENTITY_MISMATCH"}
    return multiplier, {
        "status": "VERIFIED",
        "contract_identifier": contract_id,
        "multiplier": multiplier,
        "deliverable_semantics": deliverable,
        "standard_adjusted_classification": classification,
        "authority_source": source,
        "source_sha256": digest.lower(),
        "effective_period": _get(record, "effective_period"),
    }


def _authority(contract_id: str, authority_map: Mapping[str, Any]) -> tuple[float | None, dict[str, Any]]:
    return verified_contract_multiplier(contract_id, authority_map.get(contract_id))


def dollarize_execution_costs(
    *,
    candidate_legs: Sequence[Mapping[str, Any]],
    marketable_quote_cost: Mapping[str, Any],
    structural_execution_prior: Mapping[str, Any] | None,
    multiplier_authority_by_contract: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Convert marketable, expected-entry, and legging costs leg by leg.

    ``total_cost`` and structural-prior leg totals are premium-price points
    multiplied by contracts.  USD is calculated as each leg's premium amount
    times that exact leg's authorized multiplier.  Fees are deliberately not
    synthesized; they are reported as not supplied.
    """
    authority_map = multiplier_authority_by_contract or {}
    details = list(marketable_quote_cost.get("leg_detail", ()))
    prior = structural_execution_prior
    prior_legs = list((prior or {}).get("leg_priors", ()))
    if len(details) != len(candidate_legs):
        raise ValueError("MARKETABLE_COST_LEG_COUNT_MISMATCH")
    if prior is not None and len(prior_legs) != len(candidate_legs):
        raise ValueError("STRUCTURAL_PRIOR_LEG_COUNT_MISMATCH")

    per_leg: list[dict[str, Any]] = []
    unresolved: list[str] = []
    marketable_total = 0.0
    entry_slippage_total = 0.0
    weighted_spread_total = 0.0
    marketable_complete = True
    structural_complete = prior is not None

    for index, (candidate_leg, quote_cost) in enumerate(zip(candidate_legs, details)):
        contract_id = str(candidate_leg.get("contract_id", candidate_leg.get("contract_identifier", "")))
        if not contract_id:
            raise ValueError(f"CONTRACT_ID_MISSING:{index}")
        multiplier, authority = _authority(contract_id, authority_map)
        quantity = _number(candidate_leg.get("quantity"), "candidate_quantity")
        detail_quantity = _number(quote_cost.get("quantity"), "marketable_quantity")
        if quantity <= 0 or abs(quantity - detail_quantity) > _TOL:
            raise ValueError(f"LEG_QUANTITY_MISMATCH:{contract_id}")
        action = str(quote_cost.get("action", "")).upper()
        expected_action = "BUY" if str(candidate_leg.get("side", "")).lower() in {"long", "buy"} else "SELL"
        if action != expected_action:
            raise ValueError(f"LEG_ACTION_MISMATCH:{contract_id}")
        premium_cost = _number(quote_cost.get("total_cost"), "marketable_premium_cost")
        bid = _number(quote_cost.get("bid"), "bid")
        ask = _number(quote_cost.get("ask"), "ask")
        spread_premium = ask - bid
        if spread_premium < -_TOL:
            raise ValueError(f"INVALID_LEG_SPREAD:{contract_id}")

        leg_prior = prior_legs[index] if prior is not None else None
        entry_slippage_premium = None
        entry_slippage_dollars = None
        if leg_prior is not None:
            entry_slippage_premium = _number(
                leg_prior.get("expected_entry_slippage_total"),
                "expected_entry_slippage_total",
            )
        if multiplier is None:
            unresolved.append(contract_id)
            marketable_complete = False
            structural_complete = False
        else:
            marketable_total += premium_cost * multiplier
            weighted_spread_total += spread_premium * quantity * multiplier
            if entry_slippage_premium is not None:
                entry_slippage_dollars = entry_slippage_premium * multiplier
                entry_slippage_total += entry_slippage_dollars

        per_leg.append({
            "leg_index": index,
            "contract_identifier": contract_id,
            "quantity_contracts": quantity,
            "marketable_cost_premium_points_times_contracts": premium_cost,
            "marketable_cost_dollars": premium_cost * multiplier if multiplier is not None else None,
            "expected_entry_slippage_premium_points_times_contracts": entry_slippage_premium,
            "expected_entry_slippage_dollars": entry_slippage_dollars,
            "full_spread_premium_points": spread_premium,
            "full_spread_dollars": spread_premium * quantity * multiplier if multiplier is not None else None,
            "contract_authority": authority,
        })

    premium_marketable_total = _number(
        marketable_quote_cost.get("marketable_quote_cost"), "marketable_quote_cost"
    )
    if abs(sum(x["marketable_cost_premium_points_times_contracts"] for x in per_leg) - premium_marketable_total) > _TOL:
        raise ValueError("MARKETABLE_PREMIUM_COST_PARITY_MISMATCH")

    structural_result: dict[str, Any]
    if prior is None:
        structural_result = {
            "status": "UNVALUED",
            "reason": "STRUCTURAL_EXECUTION_PRIOR_UNAVAILABLE",
            "expected_entry_slippage_dollars": None,
            "expected_legging_cost_proxy_dollars": None,
        }
    elif not structural_complete:
        structural_result = {
            "status": "UNVALUED",
            "reason": "EXACT_CONTRACT_AUTHORITY_INCOMPLETE",
            "expected_entry_slippage_dollars": None,
            "expected_legging_cost_proxy_dollars": None,
        }
    else:
        premium_slippage = _number(prior.get("expected_entry_slippage"), "expected_entry_slippage")
        raw_slippage_sum = sum(float(x["expected_entry_slippage_premium_points_times_contracts"]) for x in per_leg)
        if abs(raw_slippage_sum - premium_slippage) > _TOL:
            raise ValueError("STRUCTURAL_ENTRY_SLIPPAGE_PREMIUM_PARITY_MISMATCH")
        partial_probability = _number(
            prior.get("structure_partial_fill_probability_independence_prior"),
            "structure_partial_fill_probability_independence_prior",
        )
        fraction = _number(DEFAULT_PRIOR["legging_unwind_half_spread_fraction"], "legging_unwind_half_spread_fraction")
        legging_dollars = partial_probability * fraction * weighted_spread_total
        raw_full_spread = _number(prior.get("full_spread_unwind_proxy"), "full_spread_unwind_proxy")
        raw_legging = _number(prior.get("expected_legging_cost_proxy"), "expected_legging_cost_proxy")
        expected_raw_legging = partial_probability * fraction * raw_full_spread
        if abs(expected_raw_legging - raw_legging) > _TOL:
            raise ValueError("STRUCTURAL_LEGGING_PREMIUM_PARITY_MISMATCH")
        structural_result = {
            "status": "VERIFIED_DOLLARS",
            "expected_entry_slippage_premium_points_times_contracts": premium_slippage,
            "expected_entry_slippage_dollars": entry_slippage_total,
            "expected_legging_cost_proxy_premium_points_times_contracts": raw_legging,
            "expected_legging_cost_proxy_dollars": legging_dollars,
            "partial_fill_probability_assumption": partial_probability,
            "partial_fill_probability_class": "STRUCTURAL_PRIOR_NOT_EMPIRICALLY_CALIBRATED",
            "legging_unwind_half_spread_fraction": fraction,
        }

    return {
        "model_id": MODEL_ID,
        "model_version": MODEL_VERSION,
        "cost_unit": "USD",
        "premium_cost_unit": "OPTION_PREMIUM_POINTS_TIMES_CONTRACTS",
        "status": "VERIFIED_DOLLARS" if marketable_complete else "UNVALUED_MULTIPLIER_AUTHORITY",
        "marketable_quote_cost_premium_points_times_contracts": premium_marketable_total,
        "marketable_quote_cost_dollars": marketable_total if marketable_complete else None,
        "marketable_quote_cost_status": "VERIFIED_DOLLARS" if marketable_complete else "UNVALUED_MULTIPLIER_AUTHORITY",
        "structural_costs": structural_result,
        "fee_status": "NOT_MODELED_NO_AUTHORIZED_FEE_INPUT",
        "transaction_fees_dollars": None,
        "unresolved_contract_identifiers": sorted(set(unresolved)),
        "per_leg": per_leg,
    }
