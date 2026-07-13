from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
import json
import math
import statistics
from typing import Any


OPTION_BEHAVIOR_STATE_SCHEMA_VERSION = "signalforge_option_behavior_state.v1"

HISTORICAL_REPLAY_MODE = "historical_replay"
CURRENT_DECISION_MODE = "current_decision"
SUPPORTED_MODES = (HISTORICAL_REPLAY_MODE, CURRENT_DECISION_MODE)

LEGACY_ROW_FIELDS = (
    "date",
    "symbol",
    "option_behavior_state",
    "behavior_state",
    "iv_level",
    "liquidity_state",
    "average_implied_volatility",
    "average_spread_pct",
    "average_volume",
    "average_open_interest",
    "option_row_count",
    "source_state",
)

_DATE_KEYS = ("quote_date", "date", "decision_date", "as_of_date", "timestamp", "time")
_SYMBOL_KEYS = ("underlying_symbol", "symbol", "ticker", "market_symbol", "underlying")


def parse_date(value: Any) -> date | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def normalize_symbol(value: Any) -> str:
    if value is None:
        return ""
    symbol = str(value).strip().upper()
    if symbol in {"", "NONE", "NULL", "NAN"}:
        return ""
    return symbol


def float_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def first_present(row: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        if key in row and row.get(key) is not None:
            return row.get(key)
    return None


def classify_iv_level(avg_iv: float | None) -> str:
    """Preserve the canonical coarse IV thresholds used by historical replay."""
    if avg_iv is None:
        return "iv_unknown"
    if avg_iv < 0.25:
        return "iv_low"
    if avg_iv < 0.45:
        return "iv_moderate"
    return "iv_high"


def classify_liquidity_state(
    row_count: int,
    avg_spread_pct: float | None,
    avg_volume: float | None,
    avg_open_interest: float | None,
) -> str:
    """Preserve the canonical coarse liquidity classification."""
    has_activity = (
        (avg_volume is not None and avg_volume > 0)
        or (avg_open_interest is not None and avg_open_interest > 0)
    )

    if (
        row_count >= 10
        and avg_spread_pct is not None
        and avg_spread_pct <= 0.15
        and has_activity
    ):
        return "liquid"

    if row_count >= 3 and avg_spread_pct is not None and avg_spread_pct <= 0.30:
        return "moderate_liquidity"

    return "illiquid_or_sparse"


def parse_coarse_option_state(option_behavior_state: Any) -> dict[str, str]:
    state = str(option_behavior_state or "").strip().lower()

    iv_level = "not_provided"
    if "iv_low" in state or state.startswith("low_iv"):
        iv_level = "low"
    elif "iv_moderate" in state or state.startswith("moderate_iv"):
        iv_level = "moderate"
    elif "iv_high" in state or state.startswith("high_iv"):
        iv_level = "high"

    liquidity_state = "not_provided"
    if "moderate_liquidity" in state:
        liquidity_state = "moderate_liquidity"
    elif "illiquid" in state or "sparse" in state:
        liquidity_state = "illiquid_or_sparse"
    elif "liquid" in state:
        liquidity_state = "liquid"

    return {
        "iv_level": iv_level,
        "liquidity_state": liquidity_state,
    }


def policy_options_behavior_state(option_behavior_state: Any) -> str:
    parsed = parse_coarse_option_state(option_behavior_state)
    iv_level = parsed["iv_level"]

    if iv_level == "low":
        return "long_premium_candidate"
    if iv_level == "high":
        return "defined_risk_short_premium_candidate"
    if iv_level == "moderate":
        return "neutral_defined_risk_candidate"

    original = str(option_behavior_state or "").strip()
    return original if original else "options_behavior_needs_review"


def premium_bias_from_option_state(option_behavior_state: Any) -> str:
    parsed = parse_coarse_option_state(option_behavior_state)
    iv_level = parsed["iv_level"]

    if iv_level == "low":
        return "long_premium_bias"
    if iv_level == "high":
        return "short_premium_bias"
    if iv_level == "moderate":
        return "balanced_premium_bias"
    return "not_provided"


def strategy_family_bias_from_option_state(option_behavior_state: Any) -> str:
    parsed = parse_coarse_option_state(option_behavior_state)
    iv_level = parsed["iv_level"]

    if iv_level == "low":
        return "long_gamma_bias"
    if iv_level == "high":
        return "credit_spread_bias"
    if iv_level == "moderate":
        return "neutral_defined_risk_bias"
    return "review_required"


def normalize_option_behavior_policy_item(
    item: Mapping[str, Any],
    *,
    symbol: str | None = None,
    source_date: str | None = None,
    fallback_state: Any = None,
) -> dict[str, Any]:
    """Bridge the canonical coarse state to the policy fields used downstream.

    The mapping is intentionally conservative. It promotes existing historical
    behavior, but does not invent skew, term-structure, gamma, theta, or VRP
    classifications when their dedicated source artifacts are absent.
    """

    raw = dict(item)
    coarse_state = (
        raw.get("options_behavior_state")
        or raw.get("option_behavior_state")
        or raw.get("state")
        or fallback_state
    )
    coarse_state_text = str(coarse_state or "").strip()
    parsed = parse_coarse_option_state(coarse_state_text)

    policy_state = str(
        raw.get("policy_options_behavior_state")
        or raw.get("strategy_options_behavior_state")
        or policy_options_behavior_state(coarse_state_text)
    ).strip()

    liquidity_state = str(
        raw.get("liquidity_state")
        or raw.get("option_liquidity_state")
        or parsed["liquidity_state"]
    ).strip()

    out = dict(raw)
    if symbol:
        out.setdefault("symbol", normalize_symbol(symbol))
    out.setdefault("state", coarse_state_text)
    out.setdefault("option_behavior_state", coarse_state_text)
    out["options_behavior_state"] = policy_state
    out.setdefault("coarse_options_behavior_state", coarse_state_text)
    out.setdefault("iv_level", parsed["iv_level"])
    out.setdefault("liquidity_state", liquidity_state)
    out.setdefault("option_liquidity_state", liquidity_state)
    out.setdefault("premium_bias", premium_bias_from_option_state(coarse_state_text))

    # Conservative defaults preserve explicit missingness instead of fabricating
    # higher-order behavior states.
    out.setdefault("spread_state", "spread_not_provided")
    out.setdefault("skew_state", "skew_not_provided")
    out.setdefault("term_structure_state", "term_structure_not_provided")
    out.setdefault("theta_sensitivity_state", "theta_not_provided")
    out.setdefault("iv_expansion_state", "iv_expansion_not_provided")
    out.setdefault("gamma_concentration_state", "gamma_not_provided")
    out.setdefault("volatility_risk_premium_state", "vrp_not_provided")

    if source_date:
        out.setdefault("source_date", source_date)
        out.setdefault("as_of_date", source_date)
        out.setdefault("date", source_date)

    out.setdefault("source_state", raw.get("source_state") or "available")
    out.setdefault(
        "option_behavior_bridge_mapping",
        "coarse_state_to_policy_options_behavior_fallback",
    )
    return out


def _new_bucket() -> dict[str, Any]:
    return {
        "iv": [],
        "spread_pct": [],
        "volume": [],
        "open_interest": [],
        "row_count": 0,
    }


def _aggregate_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    allowed_dates: set[date] | None = None,
) -> dict[tuple[str, date], dict[str, Any]]:
    aggregates: dict[tuple[str, date], dict[str, Any]] = {}

    for item in rows:
        if not isinstance(item, Mapping):
            continue

        symbol = normalize_symbol(first_present(item, _SYMBOL_KEYS))
        quote_dt = parse_date(first_present(item, _DATE_KEYS))
        if not symbol or quote_dt is None:
            continue
        if allowed_dates is not None and quote_dt not in allowed_dates:
            continue

        key = (symbol, quote_dt)
        bucket = aggregates.setdefault(key, _new_bucket())
        bucket["row_count"] = int(bucket["row_count"]) + 1

        for source_keys, bucket_key in (
            (("implied_volatility", "iv", "mark_iv"), "iv"),
            (("spread_pct", "bid_ask_spread_pct"), "spread_pct"),
            (("volume", "contract_volume"), "volume"),
            (("open_interest", "oi"), "open_interest"),
        ):
            value = float_or_none(first_present(item, source_keys))
            if value is not None:
                bucket[bucket_key].append(value)

    return aggregates


def _mean(values: list[float]) -> float | None:
    return statistics.mean(values) if values else None


def _item_from_bucket(symbol: str, quote_dt: date, bucket: Mapping[str, Any], mode: str) -> dict[str, Any]:
    avg_iv = _mean(list(bucket["iv"]))
    avg_spread_pct = _mean(list(bucket["spread_pct"]))
    avg_volume = _mean(list(bucket["volume"]))
    avg_open_interest = _mean(list(bucket["open_interest"]))
    row_count = int(bucket["row_count"])

    iv_state = classify_iv_level(avg_iv)
    liquidity = classify_liquidity_state(
        row_count,
        avg_spread_pct,
        avg_volume,
        avg_open_interest,
    )
    coarse_state = f"{iv_state}_{liquidity}"
    date_text = quote_dt.isoformat()

    legacy = {
        "date": date_text,
        "symbol": symbol,
        "option_behavior_state": coarse_state,
        "behavior_state": coarse_state,
        "iv_level": iv_state,
        "liquidity_state": liquidity,
        "average_implied_volatility": avg_iv,
        "average_spread_pct": avg_spread_pct,
        "average_volume": avg_volume,
        "average_open_interest": avg_open_interest,
        "option_row_count": row_count,
        "source_state": "available",
    }

    enriched = normalize_option_behavior_policy_item(
        legacy,
        symbol=symbol,
        source_date=date_text,
        fallback_state=coarse_state,
    )
    enriched.setdefault(
        "strategy_family_bias",
        strategy_family_bias_from_option_state(coarse_state),
    )
    enriched.update(
        {
            "schema_version": OPTION_BEHAVIOR_STATE_SCHEMA_VERSION,
            "decision_mode": mode,
            "coverage_status": "ready",
            "status": "ready",
            "is_ready": True,
            "requires_manual_approval": True,
        }
    )
    return enriched


def to_legacy_historical_row(item: Mapping[str, Any]) -> dict[str, Any]:
    return {field: item.get(field) for field in LEGACY_ROW_FIELDS}


def build_signalforge_option_behavior_state(
    rows: Iterable[Mapping[str, Any]],
    *,
    mode: str = HISTORICAL_REPLAY_MODE,
    decision_date: str | date | None = None,
    quote_dates: set[date] | None = None,
) -> dict[str, Any]:
    if mode not in SUPPORTED_MODES:
        raise ValueError(f"Unsupported option behavior mode: {mode}")

    requested_decision_date = parse_date(decision_date) if decision_date is not None else None
    if decision_date is not None and requested_decision_date is None:
        raise ValueError("decision_date must be YYYY-MM-DD")

    allowed_dates = set(quote_dates) if quote_dates is not None else None
    if mode == CURRENT_DECISION_MODE and requested_decision_date is not None:
        allowed_dates = {requested_decision_date}

    aggregates = _aggregate_rows(rows, allowed_dates=allowed_dates)
    available_dates = sorted({key[1] for key in aggregates})

    blockers: list[str] = []
    resolved_decision_date: date | None = requested_decision_date

    if mode == CURRENT_DECISION_MODE:
        if resolved_decision_date is None and available_dates:
            resolved_decision_date = available_dates[-1]
        if resolved_decision_date is None:
            blockers.append("no_current_option_contract_date_available")
        elif resolved_decision_date not in available_dates:
            blockers.append("no_option_contract_rows_for_decision_date")

    selected_keys = sorted(aggregates, key=lambda key: (key[1], key[0]))
    if mode == CURRENT_DECISION_MODE and resolved_decision_date is not None:
        selected_keys = [key for key in selected_keys if key[1] == resolved_decision_date]

    items = [
        _item_from_bucket(symbol, quote_dt, aggregates[(symbol, quote_dt)], mode)
        for symbol, quote_dt in selected_keys
    ]

    if mode == HISTORICAL_REPLAY_MODE and not items:
        blockers.append("no_historical_option_behavior_rows_built")
    if mode == CURRENT_DECISION_MODE and resolved_decision_date is not None and not items:
        if "no_option_contract_rows_for_decision_date" not in blockers:
            blockers.append("no_option_contract_rows_for_decision_date")

    state_counts = Counter(str(item.get("option_behavior_state") or "unknown") for item in items)
    policy_state_counts = Counter(str(item.get("options_behavior_state") or "unknown") for item in items)
    premium_bias_counts = Counter(str(item.get("premium_bias") or "unknown") for item in items)
    liquidity_counts = Counter(str(item.get("liquidity_state") or "unknown") for item in items)

    is_ready = not blockers
    if not is_ready:
        decision_state = "blocked"
    elif mode == CURRENT_DECISION_MODE and not items:
        decision_state = "valid_no_option_behavior"
    elif mode == CURRENT_DECISION_MODE:
        decision_state = "current_option_behavior_ready"
    else:
        decision_state = "historical_option_behavior_ready"

    return {
        "artifact_type": "signalforge_option_behavior_state",
        "schema_version": OPTION_BEHAVIOR_STATE_SCHEMA_VERSION,
        "contract": "option_behavior_state",
        "adapter_type": "option_behavior_state_builder",
        "mode": mode,
        "decision_state": decision_state,
        "decision_date": resolved_decision_date.isoformat() if resolved_decision_date else None,
        "is_ready": is_ready,
        "status": "ready" if is_ready else "blocked",
        "blocker_count": len(blockers),
        "blockers": blockers,
        "requires_manual_approval": True,
        "option_behavior_items": items,
        "options_behavior_items": items,
        "summary": {
            "row_count": len(items),
            "symbol_count": len({item["symbol"] for item in items}),
            "date_count": len({item["date"] for item in items}),
            "minimum_date": min((item["date"] for item in items), default=None),
            "maximum_date": max((item["date"] for item in items), default=None),
            "option_behavior_state_counts": dict(sorted(state_counts.items())),
            "policy_options_behavior_state_counts": dict(sorted(policy_state_counts.items())),
            "premium_bias_counts": dict(sorted(premium_bias_counts.items())),
            "liquidity_state_counts": dict(sorted(liquidity_counts.items())),
        },
        "order_intent": None,
        "broker_order_id": None,
        "automatic_action": None,
        "automatic_strategy_change": None,
        "automatic_parameter_change": None,
        "automatic_pause_action": None,
        "explicit_exclusions": [
            "broker_api_calls",
            "order_routing",
            "order_submission",
            "fills",
            "live_execution",
            "automatic_maintenance_actions",
            "automatic_defense_actions",
        ],
    }


def read_jsonl(path: str | Path) -> Iterable[dict[str, Any]]:
    with Path(path).open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at line {line_number}: {exc}") from exc
            if isinstance(value, dict):
                yield value


def build_option_behavior_rows_from_jsonl(
    path: str | Path,
    *,
    mode: str = HISTORICAL_REPLAY_MODE,
    decision_date: str | date | None = None,
    quote_dates: set[date] | None = None,
    legacy_rows: bool = False,
) -> list[dict[str, Any]]:
    artifact = build_signalforge_option_behavior_state(
        read_jsonl(path),
        mode=mode,
        decision_date=decision_date,
        quote_dates=quote_dates,
    )
    rows = list(artifact["option_behavior_items"])
    if legacy_rows:
        return [to_legacy_historical_row(item) for item in rows]
    return rows
