"""Research-only lifecycle rules for two aliases and four experimental families.

This module is intentionally separate from the production execution map. It emits
date-T management-signal observations only; it never emits orders or fills.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, time
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

SCHEMA_VERSION = "signalforge_six_family_lifecycle_research_policy.v100"
POLICY_ID = "D1_SIXTEEN_FAMILY_LIFECYCLE_RULE_COVERAGE_V1"
POLICY_VERSION = "1.0.0"
NY = ZoneInfo("America/New_York")
ALIASES = {
    "bear_call_credit_spread": "call_credit_spread",
    "bull_put_credit_spread": "put_credit_spread",
}
EXPERIMENTAL = {
    "long_call_butterfly": "LONG_BUTTERFLY_MAX_PROFIT_TARGET",
    "long_put_butterfly": "LONG_BUTTERFLY_MAX_PROFIT_TARGET",
    "long_straddle": "LONG_VOLATILITY_DEBIT_TARGET",
    "long_strangle": "LONG_VOLATILITY_DEBIT_TARGET",
}
MISSING_RULE_SENSITIVITY = "LONG_BUTTERFLY_TARGET_50_PERCENT_OPENING_DEBIT_GAIN_V1"
HASH_RE = re.compile(r"^[0-9a-f]{64}$")


class LifecyclePolicyInputError(ValueError):
    """Input cannot support a valid research signal observation."""


def resolve_family_policy(family: str) -> dict[str, Any]:
    if family in ALIASES:
        return {"status": "PROVEN_RESEARCH_ALIAS_PENDING_POLICY_ACCEPTANCE",
                "family": family, "existing_rule": ALIASES[family],
                "production_execution_map_modified": False}
    if family in EXPERIMENTAL:
        return {"status": "EXPERIMENTAL_RESEARCH_POLICY_PENDING_ACCEPTANCE",
                "family": family, "rule": EXPERIMENTAL[family],
                "policy_id": POLICY_ID, "policy_version": POLICY_VERSION,
                "research_only": True}
    return {"status": "OUT_OF_SCOPE_USE_EXISTING_FAMILY_AUTHORITY", "family": family}


def _finite_nonnegative(value: Any, field: str) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise LifecyclePolicyInputError("INVALID_" + field.upper()) from exc
    if not math.isfinite(out) or out < 0:
        raise LifecyclePolicyInputError("INVALID_" + field.upper())
    return out


def _asof_quotes(*, family: str, mark_session: str, expected_legs: Sequence[Mapping[str, Any]],
                 observed_legs: Sequence[Mapping[str, Any]], observed_package_mark: Any,
                 mark_status: str) -> tuple[float, date]:
    if mark_status != "COMPLETE_PACKAGE_MARK":
        raise LifecyclePolicyInputError("PACKAGE_MARK_NOT_COMPLETE:" + str(mark_status))
    session = date.fromisoformat(mark_session)
    if not expected_legs or len(expected_legs) != len(observed_legs):
        raise LifecyclePolicyInputError("LEG_CARDINALITY_MISMATCH")
    expected_ids = [str(x.get("contract_id") or x.get("contract_identifier") or "") for x in expected_legs]
    observed_ids = [str(x.get("contract_identifier") or "") for x in observed_legs]
    if not all(expected_ids) or len(set(expected_ids)) != len(expected_ids):
        raise LifecyclePolicyInputError("EXPECTED_CONTRACT_IDENTITY_INVALID")
    if len(set(observed_ids)) != len(observed_ids) or set(expected_ids) != set(observed_ids):
        raise LifecyclePolicyInputError("EXACT_CONTRACT_IDENTITY_MISMATCH")
    expected_by_id = {str(x.get("contract_id") or x.get("contract_identifier")): x for x in expected_legs}
    observed_by_id = {str(x.get("contract_identifier")): x for x in observed_legs}
    cutoff = datetime.combine(session, time(15, 45), tzinfo=NY)
    expirations = set()
    mark = 0.0
    for contract_id in expected_ids:
        parent = expected_by_id[contract_id]
        quote = observed_by_id[contract_id]
        if quote.get("status") != "AVAILABLE" or quote.get("observation_session") != mark_session:
            raise LifecyclePolicyInputError("LEG_NOT_AVAILABLE_ON_EXACT_SESSION")
        exp = str(parent.get("expiration") or quote.get("expiration") or "")[:10]
        if not exp:
            raise LifecyclePolicyInputError("CONTRACT_EXPIRATION_MISSING")
        expirations.add(exp)
        if date.fromisoformat(exp) < session:
            raise LifecyclePolicyInputError("EXPIRED_LEG_HAS_NO_QUOTE_AUTHORITY")
        try:
            timestamp = datetime.fromisoformat(str(quote.get("quote_timestamp")))
        except (TypeError, ValueError) as exc:
            raise LifecyclePolicyInputError("LEG_QUOTE_TIMESTAMP_INVALID") from exc
        if timestamp.tzinfo is None or timestamp.astimezone(NY).date() != session or timestamp > cutoff:
            raise LifecyclePolicyInputError("LEG_QUOTE_OUTSIDE_COMMON_1545_ET_CUTOFF")
        bid = _finite_nonnegative(quote.get("bid"), "bid")
        ask = _finite_nonnegative(quote.get("ask"), "ask")
        midpoint = _finite_nonnegative(quote.get("midpoint"), "midpoint")
        if ask < bid or not math.isclose(midpoint, (bid + ask) / 2.0, rel_tol=0, abs_tol=1e-8):
            raise LifecyclePolicyInputError("INVALID_BID_ASK_MIDPOINT")
        if not HASH_RE.fullmatch(str(quote.get("source_row_sha256", ""))) or not HASH_RE.fullmatch(str(quote.get("source_checkpoint_physical_sha256", ""))):
            raise LifecyclePolicyInputError("LEG_SOURCE_HASH_INVALID")
        side = str(parent.get("side", "")).lower()
        quantity = _finite_nonnegative(parent.get("quantity"), "quantity")
        if quantity <= 0 or side not in {"long", "short"}:
            raise LifecyclePolicyInputError("PARENT_LEG_POSITION_INVALID")
        mark += quantity * bid if side == "long" else -quantity * ask
    if len(expirations) != 1:
        raise LifecyclePolicyInputError("EXPERIMENTAL_RULE_REQUIRES_COMMON_EXPIRATION")
    if not math.isclose(mark, float(observed_package_mark), rel_tol=0, abs_tol=1e-8):
        raise LifecyclePolicyInputError("SIGNED_PACKAGE_QUOTE_SIDE_ARITHMETIC_MISMATCH")
    return mark, date.fromisoformat(next(iter(expirations)))


def evaluate_eod_signal(*, family: str, candidate_key: str, scenario: str,
                        mark_session: str, next_supported_session: str | None,
                        supported_sessions: Sequence[str], opening_debit: Any,
                        quote_side_package_mark: Any, mark_status: str,
                        expected_legs: Sequence[Mapping[str, Any]],
                        observed_legs: Sequence[Mapping[str, Any]],
                        sensitivity: bool = False) -> dict[str, Any]:
    """Evaluate an EOD signal from exact per-leg quotes; never simulate execution."""
    if family not in EXPERIMENTAL:
        raise LifecyclePolicyInputError("FAMILY_NOT_IN_EXPERIMENTAL_RULE_SCOPE")
    session = date.fromisoformat(mark_session)
    future_sessions = sorted({str(x) for x in supported_sessions if str(x) > mark_session})
    if next_supported_session is None:
        if future_sessions:
            raise LifecyclePolicyInputError("NEXT_SUPPORTED_SESSION_OMITTED")
        next_session = None
    else:
        if not future_sessions or future_sessions[0] != next_supported_session:
            raise LifecyclePolicyInputError("NEXT_SESSION_NOT_NEXT_SUPPORTED_CALENDAR_DATE")
        next_session = date.fromisoformat(next_supported_session)
    mark, expiration = _asof_quotes(family=family, mark_session=mark_session,
                                    expected_legs=expected_legs, observed_legs=observed_legs,
                                    observed_package_mark=quote_side_package_mark,
                                    mark_status=mark_status)
    debit = _finite_nonnegative(opening_debit, "opening_debit")
    if debit <= 0:
        raise LifecyclePolicyInputError("OPENING_DEBIT_MUST_BE_POSITIVE")
    rights = [str(x.get("right", "")).lower() for x in expected_legs]
    sides = [str(x.get("side", "")).lower() for x in expected_legs]
    strikes = [float(x["strike"]) for x in expected_legs]
    quantities = [float(x["quantity"]) for x in expected_legs]
    if family.endswith("butterfly"):
        if len(expected_legs) != 3 or sorted(rights) != ["call", "call", "call"] and sorted(rights) != ["put", "put", "put"]:
            raise LifecyclePolicyInputError("BUTTERFLY_LEG_GEOMETRY_INVALID")
        order = sorted(zip(strikes, sides, quantities))
        if not (order[0][1] == "long" and order[1][1] == "short" and order[2][1] == "long" and
                math.isclose(order[0][2], order[2][2], abs_tol=1e-8) and
                math.isclose(order[1][2], 2 * order[0][2], abs_tol=1e-8) and
                math.isclose(order[1][0] - order[0][0], order[2][0] - order[1][0], abs_tol=1e-8)):
            raise LifecyclePolicyInputError("BUTTERFLY_1_MINUS_2_PLUS_1_GEOMETRY_REQUIRED")
        max_profit = max((order[2][0] - order[1][0]) * order[0][2] - debit, 0.0)
        target_gain = 0.5 * max_profit
    else:
        if len(expected_legs) != 2 or any(x != "long" for x in sides) or sorted(rights) != ["call", "put"]:
            raise LifecyclePolicyInputError("LONG_VOLATILITY_LEG_GEOMETRY_INVALID")
        if not math.isclose(quantities[0], quantities[1], abs_tol=1e-8):
            raise LifecyclePolicyInputError("LONG_VOLATILITY_QUANTITY_RATIO_INVALID")
        strikes_by_right = {str(x["right"]).lower(): float(x["strike"]) for x in expected_legs}
        if family == "long_straddle" and not math.isclose(strikes_by_right["call"], strikes_by_right["put"], abs_tol=1e-8):
            raise LifecyclePolicyInputError("STRADDLE_MUST_HAVE_SAME_STRIKE")
        if family == "long_strangle" and not strikes_by_right["put"] < strikes_by_right["call"]:
            raise LifecyclePolicyInputError("STRANGLE_STRIKE_ORDER_INVALID")
        target_gain = 0.5 * debit
    gain = mark - debit
    dte = (expiration - session).days
    signals = []
    if gain >= target_gain:
        signals.append("PROFIT_TARGET_OBSERVED_AT_EOD")
    if gain <= -0.5 * debit:
        signals.append("STOP_THRESHOLD_OBSERVED_AT_EOD")
    if dte <= 7:
        signals.append("DTE_THRESHOLD_OBSERVED_AT_EOD")
    sensitivity_result = None
    if sensitivity and family.endswith("butterfly"):
        sensitivity_result = gain >= 0.5 * debit
    return {
        "record_type": "SIGNALFORGE_EXPERIMENTAL_LIFECYCLE_SIGNAL_OBSERVATION_V100",
        "candidate_key": candidate_key,
        "scenario": scenario,
        "strategy_family": family,
        "policy_id": POLICY_ID,
        "policy_version": POLICY_VERSION,
        "experimental_policy": True,
        "signal_session": mark_session,
        "quote_side_package_mark_premium_units": mark,
        "opening_debit_premium_units": debit,
        "mark_minus_debit_premium_units": gain,
        "dte_calendar_days": dte,
        "signal_types": signals,
        "butterfly_debit_target_sensitivity_triggered": sensitivity_result,
        "hypothetical_close_order_eligible_session": next_supported_session if signals else None,
        "eligible_order_session_used_to_decide_signal": False,
        "exit_execution_status": "NOT_MODELED_NO_FILL_OR_ORDER_CLAIM",
        "actual_execution_status": "NOT_OBSERVED",
        "terminal_status": ("SIGNAL_OBSERVED_NEXT_SESSION_UNAVAILABLE" if signals and next_session is None else
                            "SIGNAL_OBSERVED_NOT_EXECUTED" if signals else "NO_SIGNAL_OBSERVED"),
        "expiration_lifecycle_status": "SEPARATE_UNRESOLVED_LIFECYCLE_POLICY",
        "valuation_unit": "PREMIUM_POINTS_X_CONTRACTS",
        "verified_dollar_outcome": None,
    }
