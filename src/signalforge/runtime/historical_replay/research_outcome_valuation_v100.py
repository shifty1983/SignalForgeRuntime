"""Non-dollar quote marks and explicitly authorized economic sensitivities.

This downstream layer consumes, but never mutates, Stage 06 candidates. It does
not select horizons or infer contract specifications.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from typing import Any, Mapping


class ResearchValuationError(ValueError):
    pass


def _positive_price(value: Any, field: str) -> float:
    try:
        price = float(value)
    except (TypeError, ValueError) as exc:
        raise ResearchValuationError(f"{field}_missing_or_invalid") from exc
    if price < 0 or price != price or price == float("inf"):
        raise ResearchValuationError(f"{field}_missing_or_invalid")
    return price


def quote_mark_record(
    candidate: Mapping[str, Any], entry_basis: Mapping[str, Any],
    exit_quotes: Mapping[int, Mapping[str, Any]], *,
    observation_timestamp: str, exit_quote_source_path: str,
    exit_quote_source_sha256: str, max_quote_age_seconds: int,
    max_leg_sync_seconds: int,
) -> dict[str, Any]:
    """Return separate per-leg price-unit marks; never aggregate contracts/legs.

    Exit quotes must already have been selected at or before the authorized
    evaluation instant. Bid/ask values are observations, not transactions.
    """
    original = deepcopy(dict(candidate))
    if len(exit_quote_source_sha256) != 64 or any(c not in "0123456789abcdef" for c in exit_quote_source_sha256.lower()):
        raise ResearchValuationError("exit_quote_source_sha256_invalid")
    if max_quote_age_seconds < 0 or max_leg_sync_seconds < 0:
        raise ResearchValuationError("quote_eligibility_limit_invalid")
    try:
        target = __import__("datetime").datetime.fromisoformat(observation_timestamp.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ResearchValuationError("target_timestamp_invalid") from exc
    if target.tzinfo is None or target.utcoffset() is None:
        raise ResearchValuationError("target_timestamp_timezone_required")
    if entry_basis.get("entry_basis_status") != "MODELED_ENTRY_BASIS_AVAILABLE":
        return {"candidate_key": candidate.get("candidate_key"), "candidate": original,
                "category": "QUOTE_BASED_RESEARCH_MARK", "status": "ENTRY_UNAVAILABLE",
                "reason_code": entry_basis.get("entry_basis_status"), "leg_marks": []}
    details = entry_basis["consumer_row"]["execution_fill"]["marketable_quote_cost"]["leg_detail"]
    marks = []
    eligible_exit_times = []
    for i, detail in enumerate(details):
        quote = exit_quotes.get(i)
        if quote is None:
            marks.append({"leg_index": i, "status": "EXIT_QUOTE_MISSING", "price_unit_change": None})
            continue
        quote_sha = str(quote.get("source_sha256") or exit_quote_source_sha256).lower()
        if len(quote_sha) != 64 or any(c not in "0123456789abcdef" for c in quote_sha):
            marks.append({"leg_index": i, "status": "EXIT_QUOTE_SOURCE_HASH_INVALID", "price_unit_change": None})
            continue
        quote_row_sha = str(quote.get("source_row_sha256") or hashlib.sha256(json.dumps(
            {k: v for k, v in quote.items() if not k.startswith("source_")}, sort_keys=True,
            separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()).lower()
        if len(quote_row_sha) != 64 or any(c not in "0123456789abcdef" for c in quote_row_sha):
            marks.append({"leg_index": i, "status": "EXIT_QUOTE_ROW_HASH_INVALID", "price_unit_change": None})
            continue
        try:
            quote_time = __import__("datetime").datetime.fromisoformat(str(quote.get("timestamp", "")).replace("Z", "+00:00"))
        except ValueError:
            quote_time = None
        if quote_time is None or quote_time.tzinfo is None or quote_time.utcoffset() is None:
            marks.append({"leg_index": i, "status": "EXIT_TIMESTAMP_INVALID", "price_unit_change": None})
            continue
        age = (target.astimezone(quote_time.tzinfo) - quote_time).total_seconds()
        if age < 0:
            marks.append({"leg_index": i, "status": "FUTURE_QUOTE_AFTER_HORIZON", "price_unit_change": None})
            continue
        if age > max_quote_age_seconds:
            marks.append({"leg_index": i, "status": "STALE_EXIT_QUOTE", "price_unit_change": None})
            continue
        try:
            bid, ask = (_positive_price(quote.get(k), k) for k in ("bid", "ask"))
            if bid > ask:
                raise ResearchValuationError("CROSSED_EXIT_QUOTE")
            if quote.get("mid") is None:
                mid = (bid + ask) / 2
                midpoint_kind = "BID_ASK_ARITHMETIC_MIDPOINT"
            else:
                mid = _positive_price(quote.get("mid"), "mid")
                midpoint_kind = "SOURCE_OBSERVED_MIDPOINT"
            entry = _positive_price(detail.get("marketable_price"), "entry_marketable_price")
            qty = float(detail["quantity"])
            if qty <= 0:
                raise ResearchValuationError("leg_quantity_invalid")
        except (ResearchValuationError, KeyError, TypeError, ValueError) as exc:
            marks.append({"leg_index": i, "status": str(exc), "price_unit_change": None})
            continue
        side = str(detail["side"]).lower()
        if side not in {"long", "short"}:
            raise ResearchValuationError("leg_side_invalid")
        sign = 1 if side == "long" else -1
        eligible_exit_times.append(quote_time.astimezone(target.tzinfo))
        executable_side_mark = bid if side == "long" else ask
        marks.append({
            "leg_index": i, "status": "MARK_AVAILABLE",
            "contract_identity": {k: detail[k] for k in ("symbol", "expiration", "right", "strike")},
            "side": side, "signed_quantity": sign * qty,
            "entry_price": entry, "entry_price_kind": "MODELED_MARKETABLE_SIDE_NOT_FILL",
            "exit_observed_bid": bid, "exit_observed_ask": ask,
            "exit_observed_midpoint": mid, "exit_timestamp": observation_timestamp,
            "exit_quote_timestamp": quote_time.isoformat(),
            "exit_midpoint_kind": midpoint_kind,
            "exit_quote_source_path": str(quote.get("source_path") or exit_quote_source_path),
            "exit_quote_source_sha256": quote_sha,
            "exit_quote_row_sha256": quote_row_sha,
            "exit_executable_side_reference": executable_side_mark,
            "theoretical_midpoint_price_change": mid - entry,
            "quote_side_executable_reference_price_change": executable_side_mark - entry,
            "signed_theoretical_midpoint_contribution_per_contract_unit": sign * (mid - entry),
            "signed_quote_side_contribution_per_contract_unit": sign * (executable_side_mark - entry),
            "price_unit": "option_premium_price_per_contract_unit",
            "multiplier_applied": False,
        })
    if len(eligible_exit_times) > 1:
        skew = (max(eligible_exit_times) - min(eligible_exit_times)).total_seconds()
        if skew > max_leg_sync_seconds:
            for mark in marks:
                if mark.get("status") == "MARK_AVAILABLE":
                    mark["status"] = "UNSYNCHRONIZED_EXIT_QUOTES"
                    mark["price_unit_change"] = None
                    mark["signed_theoretical_midpoint_contribution_per_contract_unit"] = None
                    mark["signed_quote_side_contribution_per_contract_unit"] = None
    return {"candidate_key": candidate.get("candidate_key"), "candidate": original,
            "category": "QUOTE_BASED_RESEARCH_MARK", "status": "PARTIAL" if any(m["status"] != "MARK_AVAILABLE" for m in marks) else "COMPLETE",
            "valuation_scope": "PER_LEG_ONLY_NO_STRUCTURE_DOLLAR_OR_PERCENT_RETURN",
            "entry_source_kind": "OBSERVED_BID_ASK_WITH_MODELED_MARKETABLE_ENTRY_PRICE",
            "exit_source_kind": "OBSERVED_HISTORICAL_QUOTE_NOT_TRANSACTION",
            "actual_transactions_claimed": False, "leg_marks": marks}


def multiplier_sensitivity(mark: Mapping[str, Any], *, multiplier: float = 100,
                           owner_approval_id: str | None = None) -> dict[str, Any]:
    """Apply a declared assumption to each leg independently; never call verified."""
    if not owner_approval_id:
        raise ResearchValuationError("owner_approval_required_for_standard_assumption")
    if multiplier <= 0:
        raise ResearchValuationError("assumed_multiplier_invalid")
    results = []
    for leg in mark.get("leg_marks", []):
        value = leg.get("quote_side_executable_reference_price_change")
        results.append({"leg_index": leg["leg_index"], "status": leg["status"],
                        "assumed_multiplier": multiplier,
                        "assumption_approval_id": owner_approval_id,
                        "assumption_is_not_authority": True,
                        "per_leg_gross_value_sensitivity": None if value is None else value * leg["signed_quantity"] * multiplier})
    return {"category": "STANDARD_PRODUCT_ASSUMPTION_SENSITIVITY",
            "economic_verification": "NOT_VERIFIED", "leg_sensitivities": results}


def verified_economic_valuation(mark: Mapping[str, Any], specifications: Mapping[int, Mapping[str, Any]], *,
                                valuation_date: str) -> dict[str, Any]:
    """Value per leg only when effective-dated multiplier authority is explicit."""
    results = []
    for leg in mark.get("leg_marks", []):
        spec = specifications.get(leg["leg_index"])
        if not spec or spec.get("authority_status") not in {"VERIFIED_STANDARD", "VERIFIED_ADJUSTED"}:
            results.append({"leg_index": leg["leg_index"], "status": "CONTRACT_SPEC_UNRESOLVED", "value": None})
            continue
        if (not spec.get("effective_from") or not spec.get("effective_to") or not spec.get("source_id")
                or not spec.get("physical_series_id") or not spec.get("deliverable")
                or spec.get("contract_identity") != leg.get("contract_identity")):
            results.append({"leg_index": leg["leg_index"], "status": "CONTRACT_AUTHORITY_INCOMPLETE", "value": None})
            continue
        if not spec["effective_from"] <= valuation_date <= spec["effective_to"]:
            results.append({"leg_index": leg["leg_index"], "status": "CONTRACT_AUTHORITY_OUTSIDE_EFFECTIVE_PERIOD", "value": None})
            continue
        mult = spec.get("premium_multiplier")
        if isinstance(mult, bool) or not isinstance(mult, (int, float)) or mult <= 0:
            results.append({"leg_index": leg["leg_index"], "status": "PREMIUM_MULTIPLIER_UNRESOLVED", "value": None})
            continue
        px = leg.get("quote_side_executable_reference_price_change")
        results.append({"leg_index": leg["leg_index"], "status": "VERIFIED_ECONOMIC_LEG_VALUE" if px is not None else leg["status"],
                        "value": None if px is None else px * leg["signed_quantity"] * mult,
                        "premium_multiplier": mult, "authority_status": spec["authority_status"],
                        "physical_series_id": spec["physical_series_id"], "authority_source_id": spec["source_id"], "effective_from": spec["effective_from"],
                        "effective_to": spec["effective_to"], "deliverable": spec["deliverable"]})
    return {"category": "VERIFIED_ECONOMIC_VALUATION", "leg_values": results,
            "structure_value": None, "structure_aggregation": "NOT_EMITTED_BY_THIS_PER_LEG_CONTRACT"}
