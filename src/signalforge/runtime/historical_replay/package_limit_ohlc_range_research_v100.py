"""Retained-EOD OHLC range-touch research layered on package-limit scenarios.

This module classifies modeled range feasibility only. It never asserts a fill,
simultaneous multileg market, empirical fill probability, or actual execution.
"""
from __future__ import annotations

from datetime import date, datetime
import math
from typing import Any, Mapping, Sequence


class OHLCResearchError(ValueError):
    """Invalid evidence or order inputs for the bounded OHLC research model."""


STATUS_RANGE_TOUCH = "OHLC_RANGE_TOUCH_MODELED_FILL"
STATUS_MULTILEG_FEASIBLE = "OPTIMISTIC_MULTILEG_RANGE_FEASIBILITY"
STATUS_NO_TOUCH = "OHLC_NO_TOUCH_IN_RECORDED_RANGE"
STATUS_UNAVAILABLE = "OHLC_UNAVAILABLE"
STATUS_LIFECYCLE_BLOCKED = "EXPIRATION_OR_LIFECYCLE_BLOCKED"


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise OHLCResearchError(f"{field}_INVALID")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise OHLCResearchError(f"{field}_INVALID") from exc
    if not math.isfinite(number):
        raise OHLCResearchError(f"{field}_INVALID")
    return number


def _day(value: Any, field: str) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError) as exc:
        raise OHLCResearchError(f"{field}_INVALID") from exc


def contract_key(contract_id: str) -> tuple[str, str, str, float]:
    parts = str(contract_id).split("|")
    if len(parts) != 4:
        raise OHLCResearchError("CONTRACT_ID_INVALID")
    symbol, expiration, right, strike_text = parts
    if not symbol or right.lower() not in {"call", "put"}:
        raise OHLCResearchError("CONTRACT_ID_INVALID")
    expiration_day = _day(expiration, "CONTRACT_EXPIRATION")
    strike = _finite(strike_text, "CONTRACT_STRIKE")
    if strike < 0:
        raise OHLCResearchError("CONTRACT_STRIKE_INVALID")
    return symbol.upper(), expiration_day.isoformat(), right.lower(), strike


def validate_bar(
    row: Mapping[str, Any], *, contract_id: str, session: str,
    expected_source_sha256: str | None = None,
) -> dict[str, Any]:
    """Validate one normalized ThetaData greeks_eod OHLC row and provenance."""
    expected_key = contract_key(contract_id)
    try:
        actual_key = (
            str(row["symbol"]).upper(),
            _day(row["expiration"], "EXPIRATION").isoformat(),
            str(row["right"]).lower(),
            _finite(row["strike"], "STRIKE"),
        )
    except KeyError as exc:
        raise OHLCResearchError("OHLC_CONTRACT_FIELD_MISSING") from exc
    if actual_key != expected_key:
        raise OHLCResearchError("OHLC_WRONG_CONTRACT")
    expected_session = _day(session, "SESSION")
    try:
        actual_session = _day(row.get("observation_date"), "OBSERVATION_DATE")
    except OHLCResearchError as exc:
        raise OHLCResearchError("OHLC_SESSION_FIELD_MISSING") from exc
    if actual_session != expected_session:
        raise OHLCResearchError("OHLC_WRONG_SESSION")
    if not expected_source_sha256 or len(expected_source_sha256) != 64:
        raise OHLCResearchError("OHLC_EXPECTED_SOURCE_HASH_REQUIRED")
    actual_source_sha256 = str(row.get("source_sha256") or "").lower()
    if actual_source_sha256 != expected_source_sha256.lower():
        raise OHLCResearchError("OHLC_SOURCE_IDENTITY_MISMATCH")
    source_row_sha256 = str(row.get("source_row_sha256") or "").lower()
    if len(source_row_sha256) != 64:
        raise OHLCResearchError("OHLC_SOURCE_ROW_HASH_REQUIRED")
    source_path = str(row.get("source_path") or "")
    if not source_path:
        raise OHLCResearchError("OHLC_SOURCE_PATH_REQUIRED")
    timestamp = str(row.get("timestamp") or "")
    try:
        parsed_timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise OHLCResearchError("OHLC_SOURCE_TIMESTAMP_INVALID") from exc
    if parsed_timestamp.date() != expected_session:
        raise OHLCResearchError("OHLC_SOURCE_TIMESTAMP_SESSION_MISMATCH")

    values = {name: _finite(row.get(name), name.upper()) for name in ("open", "high", "low", "close")}
    if any(value < 0 for value in values.values()):
        raise OHLCResearchError("OHLC_NEGATIVE_PRICE")
    if values["high"] < max(values["open"], values["low"], values["close"]):
        raise OHLCResearchError("OHLC_HIGH_BOUND_INVALID")
    if values["low"] > min(values["open"], values["high"], values["close"]):
        raise OHLCResearchError("OHLC_LOW_BOUND_INVALID")
    volume = _finite(row.get("volume"), "VOLUME")
    trade_count = _finite(row.get("count"), "TRADE_COUNT")
    return {
        "contract_id": contract_id,
        "session": expected_session.isoformat(),
        "timestamp": timestamp,
        **values,
        "volume": volume,
        "trade_count": trade_count,
        "source_path": source_path,
        "source_sha256": actual_source_sha256,
        "source_row_sha256": source_row_sha256,
        "availability_classification": "FINAL_SESSION_EOD_REPORT_AFTER_SESSION; exact historical arrival time not asserted",
    }


def evaluate_order_range(
    *,
    order_legs: Sequence[Mapping[str, Any]],
    bars_by_contract: Mapping[str, Mapping[str, Any]],
    limit_premium_units: float | None,
    decision_session: str,
    execution_session: str,
    source_hash_by_contract: Mapping[str, str],
) -> dict[str, Any]:
    """Evaluate one fixed package/single-leg limit against a session's OHLC.

    `limit_premium_units` is signed cash outflow: positive debit, negative
    credit, as in the accepted quote-package engine. For a single leg the
    caller supplies the positive option-price limit and action explicitly.
    """
    decision_day = _day(decision_session, "DECISION_SESSION")
    execution_day = _day(execution_session, "EXECUTION_SESSION")
    if execution_day <= decision_day:
        raise OHLCResearchError("OHLC_EXECUTION_NOT_AFTER_DECISION")
    if not order_legs:
        raise OHLCResearchError("ORDER_LEGS_REQUIRED")
    if limit_premium_units is None:
        return {"classification": "OHLC_UNAVAILABLE", "reason": "NO_FIXED_LIMIT_REFERENCE", "bars": []}
    limit = _finite(limit_premium_units, "LIMIT")

    normalized_legs: list[dict[str, Any]] = []
    bars: list[dict[str, Any]] = []
    for leg in order_legs:
        contract_id = str(leg.get("contract_id") or leg.get("contract_identifier") or "")
        key = contract_key(contract_id)
        action = str(leg.get("action") or "").upper()
        if action not in {"BUY", "SELL"}:
            raise OHLCResearchError("ORDER_ACTION_INVALID")
        quantity = _finite(leg.get("quantity_contracts", leg.get("quantity")), "QUANTITY")
        if quantity <= 0:
            raise OHLCResearchError("QUANTITY_INVALID")
        if _day(key[1], "EXPIRATION") <= execution_day:
            return {
                "classification": STATUS_LIFECYCLE_BLOCKED,
                "reason": "CONTRACT_EXPIRED_ON_OR_BEFORE_EXECUTION_SESSION",
                "limit_premium_units": limit,
                "bars": bars,
            }
        raw_bar = bars_by_contract.get(contract_id)
        if raw_bar is None:
            return {
                "classification": STATUS_UNAVAILABLE,
                "reason": "EXACT_CONTRACT_SESSION_BAR_MISSING",
                "limit_premium_units": limit,
                "bars": bars,
            }
        source_hash = source_hash_by_contract.get(contract_id)
        try:
            bar = validate_bar(raw_bar, contract_id=contract_id, session=execution_session,
                               expected_source_sha256=source_hash)
        except OHLCResearchError as exc:
            return {"classification": STATUS_UNAVAILABLE, "reason": str(exc),
                    "limit_premium_units": limit, "bars": bars}
        if bar["volume"] <= 0 or bar["trade_count"] <= 0:
            return {
                "classification": STATUS_UNAVAILABLE,
                "reason": "ZERO_VOLUME_OR_TRADE_COUNT",
                "limit_premium_units": limit,
                "bars": [*bars, bar],
            }
        signed_min = quantity * (bar["low"] if action == "BUY" else -bar["high"])
        signed_max = quantity * (bar["high"] if action == "BUY" else -bar["low"])
        normalized_legs.append({"contract_id": contract_id, "action": action,
                                "quantity_contracts": quantity, "signed_min": signed_min,
                                "signed_max": signed_max})
        bars.append(bar)

    package_min = sum(leg["signed_min"] for leg in normalized_legs)
    package_max = sum(leg["signed_max"] for leg in normalized_legs)
    if len(order_legs) == 1:
        bar = bars[0]
        leg = normalized_legs[0]
        option_limit = abs(limit) / leg["quantity_contracts"]
        touched = (bar["low"] <= option_limit + 1e-12) if leg["action"] == "BUY" else (bar["high"] + 1e-12 >= option_limit)
        classification = STATUS_RANGE_TOUCH if touched else STATUS_NO_TOUCH
        return {
            "classification": classification,
            "reason": None if touched else "LIMIT_OUTSIDE_RECORDED_TRADE_RANGE",
            "limit_premium_units": limit,
            "package_min_cashflow_premium_units": package_min,
            "package_max_cashflow_premium_units": package_max,
            "leg_quantity_and_action": normalized_legs,
            "bars": bars,
            "actual_fill": False,
        }

    # Independently favorable extrema form an optimistic feasibility bound;
    # no assertion is made that the leg extrema were simultaneous.
    touched = package_min <= limit + 1e-12
    return {
        "classification": STATUS_MULTILEG_FEASIBLE if touched else STATUS_NO_TOUCH,
        "reason": None if touched else "OPTIMISTIC_PACKAGE_BOUND_OUTSIDE_LIMIT",
        "limit_premium_units": limit,
        "package_min_cashflow_premium_units": package_min,
        "package_max_cashflow_premium_units": package_max,
        "leg_quantity_and_action": normalized_legs,
        "bars": bars,
        "simultaneous_leg_extrema_claimed": False,
        "actual_fill": False,
    }
