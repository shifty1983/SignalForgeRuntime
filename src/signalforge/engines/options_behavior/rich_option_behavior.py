from __future__ import annotations

# _RICH_OPTION_BEHAVIOR_CORE_V1

import math
import statistics
from collections import defaultdict
from datetime import date
from typing import Any, Iterable, Mapping, Optional, Sequence


RICH_OPTION_FEATURES: tuple[str, ...] = (
    "contract_row_count",
    "expiration_count",
    "strike_count",
    "call_contract_count",
    "put_contract_count",
    "valid_quote_rate",
    "greek_complete_rate",
    "average_implied_volatility",
    "median_implied_volatility",
    "atm_implied_volatility",
    "atm_contract_count",
    "iv_stddev",
    "iv_range",
    "iv_coefficient_of_variation",
    "iv_rank_percentile_20",
    "iv_rank_percentile_full",
    "iv_change_1",
    "iv_change_5",
    "iv_change_20",
    "iv_expansion_state",
    "iv_level_state",
    "realized_volatility",
    "implied_realized_spread",
    "implied_realized_ratio",
    "volatility_risk_premium_state",
    "put_atm_iv",
    "call_atm_iv",
    "put_call_atm_iv_spread",
    "put_25d_iv",
    "call_25d_iv",
    "put_call_25d_skew",
    "downside_skew_slope",
    "upside_skew_slope",
    "skew_state",
    "skew_contract_count",
    "front_expiration",
    "back_expiration",
    "front_dte",
    "back_dte",
    "front_atm_iv",
    "back_atm_iv",
    "front_back_iv_spread",
    "term_structure_slope_per_day",
    "term_structure_curvature",
    "forward_volatility_annualized",
    "term_structure_shape",
    "term_expiration_count",
    "average_spread_pct",
    "median_spread_pct",
    "p90_spread_pct",
    "tight_spread_contract_rate",
    "average_open_interest",
    "median_open_interest",
    "total_open_interest",
    "average_volume",
    "median_volume",
    "total_volume",
    "volume_open_interest_ratio",
    "put_call_open_interest_ratio",
    "put_call_volume_ratio",
    "liquidity_state",
    "spread_state",
    "liquidity_persistence_state",
    "expiration_depth_state",
    "strike_depth_state",
    "average_abs_delta",
    "delta_balance",
    "gamma_oi_total",
    "gamma_top_strike_share",
    "gamma_hhi",
    "gamma_concentration_state",
    "theta_oi_weighted",
    "theta_abs_oi_weighted",
    "theta_sensitivity_percentile_20",
    "theta_sensitivity_state",
    "vega_oi_weighted",
    "vega_abs_oi_weighted",
    "vega_sensitivity_percentile_20",
    "vega_sensitivity_state",
    "surface_dislocation_score",
    "surface_dislocation_state",
)


FEATURE_CAPABILITY_MAP: dict[str, str] = {
    "iv_rank_percentile_20": "iv_rank_percentile",
    "iv_rank_percentile_full": "iv_rank_percentile",
    "iv_change_1": "iv_expansion_contraction",
    "iv_change_5": "iv_expansion_contraction",
    "iv_change_20": "iv_expansion_contraction",
    "iv_expansion_state": "iv_expansion_contraction",
    "realized_volatility": "volatility_risk_premium",
    "implied_realized_spread": "volatility_risk_premium",
    "implied_realized_ratio": "volatility_risk_premium",
    "volatility_risk_premium_state": "volatility_risk_premium",
    "put_atm_iv": "skew_behavior",
    "call_atm_iv": "skew_behavior",
    "put_call_atm_iv_spread": "skew_behavior",
    "put_25d_iv": "skew_behavior",
    "call_25d_iv": "skew_behavior",
    "put_call_25d_skew": "skew_behavior",
    "downside_skew_slope": "skew_behavior",
    "upside_skew_slope": "skew_behavior",
    "skew_state": "skew_behavior",
    "skew_contract_count": "skew_behavior",
    "front_expiration": "term_structure_behavior",
    "back_expiration": "term_structure_behavior",
    "front_dte": "term_structure_behavior",
    "back_dte": "term_structure_behavior",
    "front_atm_iv": "term_structure_behavior",
    "back_atm_iv": "term_structure_behavior",
    "front_back_iv_spread": "term_structure_behavior",
    "term_structure_slope_per_day": "term_structure_behavior",
    "term_structure_curvature": "term_structure_behavior",
    "forward_volatility_annualized": "term_structure_behavior",
    "term_structure_shape": "term_structure_behavior",
    "term_expiration_count": "term_structure_behavior",
    "gamma_oi_total": "gamma_concentration",
    "gamma_top_strike_share": "gamma_concentration",
    "gamma_hhi": "gamma_concentration",
    "gamma_concentration_state": "gamma_concentration",
    "theta_oi_weighted": "theta_sensitivity",
    "theta_abs_oi_weighted": "theta_sensitivity",
    "theta_sensitivity_percentile_20": "theta_sensitivity",
    "theta_sensitivity_state": "theta_sensitivity",
    "vega_oi_weighted": "vega_sensitivity",
    "vega_abs_oi_weighted": "vega_sensitivity",
    "vega_sensitivity_percentile_20": "vega_sensitivity",
    "vega_sensitivity_state": "vega_sensitivity",
}


MISSING_TEXT = {
    "",
    "none",
    "null",
    "nan",
    "n/a",
    "na",
    "missing",
    "unknown",
    "not_provided",
    "unavailable",
}


def _clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _number(value: Any) -> Optional[float]:
    if value is None:
        return None

    try:
        result = float(value)
    except (TypeError, ValueError):
        return None

    return result if math.isfinite(result) else None


def _first_not_none(*values: Any) -> Any:
    for value in values:
        if value is not None:
            return value

    return None


def _date_text(value: Any) -> Optional[str]:
    text = _clean(value)

    if len(text) < 10:
        return None

    candidate = text[:10]

    try:
        date.fromisoformat(candidate)
    except ValueError:
        return None

    return candidate


def _right(value: Any) -> Optional[str]:
    text = _clean(value).lower()

    if text in {"c", "call", "calls"}:
        return "call"

    if text in {"p", "put", "puts"}:
        return "put"

    return None


def _mean(values: Sequence[float]) -> Optional[float]:
    return statistics.fmean(values) if values else None


def _median(values: Sequence[float]) -> Optional[float]:
    return statistics.median(values) if values else None


def _p90(values: Sequence[float]) -> Optional[float]:
    if not values:
        return None

    ordered = sorted(values)

    if len(ordered) == 1:
        return ordered[0]

    position = 0.90 * (len(ordered) - 1)
    lower = int(math.floor(position))
    upper = int(math.ceil(position))

    if lower == upper:
        return ordered[lower]

    weight = position - lower
    return (
        ordered[lower] * (1.0 - weight)
        + ordered[upper] * weight
    )


def _safe_ratio(
    numerator: Optional[float],
    denominator: Optional[float],
) -> Optional[float]:
    if numerator is None or denominator in {None, 0}:
        return None
    return numerator / denominator


def _weighted_average(
    pairs: Iterable[tuple[float, float]],
) -> Optional[float]:
    numerator = 0.0
    denominator = 0.0

    for value, weight in pairs:
        if not math.isfinite(value) or not math.isfinite(weight):
            continue

        if weight <= 0:
            continue

        numerator += value * weight
        denominator += weight

    return numerator / denominator if denominator > 0 else None


def _percentile(
    current: Optional[float],
    history: Sequence[float],
) -> Optional[float]:
    if current is None or not history:
        return None

    values = [
        value
        for value in history
        if math.isfinite(value)
    ]

    if not values:
        return None

    below = sum(value < current for value in values)
    equal = sum(value == current for value in values)
    return (below + 0.5 * equal) / len(values)


def _normalize_row(
    row: Mapping[str, Any],
) -> dict[str, Any]:
    quote_date = _date_text(
        row.get("quote_date")
        or row.get("decision_date")
        or row.get("date")
    )
    expiration = _date_text(
        row.get("expiration")
        or row.get("expiration_date")
        or row.get("expiry")
    )
    right = _right(
        row.get("option_right")
        or row.get("right")
        or row.get("option_type")
    )
    strike = _number(
        _first_not_none(
            row.get("strike"),
            row.get("strike_price"),
        )
    )
    underlying_price = _number(
        _first_not_none(
            row.get("underlying_price"),
            row.get("spot"),
        )
    )
    delta = _number(row.get("delta"))
    moneyness = _number(row.get("moneyness"))
    dte = _number(row.get("dte"))

    if (
        dte is None
        and quote_date is not None
        and expiration is not None
    ):
        dte = float(
            (
                date.fromisoformat(expiration)
                - date.fromisoformat(quote_date)
            ).days
        )

    if (
        moneyness is None
        and strike is not None
        and underlying_price not in {None, 0}
    ):
        moneyness = strike / underlying_price

    bid = _number(row.get("bid"))
    ask = _number(row.get("ask"))
    spread_pct = _number(row.get("spread_pct"))

    if (
        spread_pct is None
        and bid is not None
        and ask is not None
    ):
        midpoint = (bid + ask) / 2.0

        if midpoint > 0 and ask >= bid:
            spread_pct = (ask - bid) / midpoint

    return {
        "underlying_symbol": _clean(
            row.get("underlying_symbol")
            or row.get("symbol")
        ).upper(),
        "quote_date": quote_date,
        "expiration": expiration,
        "strike": strike,
        "option_right": right,
        "bid": bid,
        "ask": ask,
        "implied_volatility": _number(
            _first_not_none(
                row.get("implied_volatility"),
                row.get("iv"),
            )
        ),
        "delta": delta,
        "gamma": _number(row.get("gamma")),
        "theta": _number(row.get("theta")),
        "vega": _number(row.get("vega")),
        "open_interest": _number(
            row.get("open_interest")
        ),
        "volume": _number(row.get("volume")),
        "underlying_price": underlying_price,
        "dte": dte,
        "moneyness": moneyness,
        "spread_pct": spread_pct,
        "mid_price": _number(
            _first_not_none(
                row.get("mid_price"),
                row.get("mid"),
            )
        ),
    }


def _state_for_value(value: Any) -> str:
    if value is None:
        return "missing"

    if isinstance(value, float) and not math.isfinite(value):
        return "missing"

    text = _clean(value).lower()

    if text in MISSING_TEXT:
        return "missing"

    if text in {
        "sample_limited",
        "insufficient_history",
        "insufficient_sample",
    }:
        return "constrained"

    return "available"


def _atm(row: Mapping[str, Any]) -> bool:
    moneyness = _number(row.get("moneyness"))
    delta = _number(row.get("delta"))

    if moneyness is not None and abs(moneyness - 1.0) <= 0.05:
        return True

    if delta is not None and 0.35 <= abs(delta) <= 0.65:
        return True

    return False


def _wing_25d(
    rows: Sequence[Mapping[str, Any]],
    right: str,
) -> tuple[Optional[float], Optional[float], int]:
    candidates: list[tuple[float, float, float]] = []

    for row in rows:
        if row.get("option_right") != right:
            continue

        iv = _number(row.get("implied_volatility"))
        delta = _number(row.get("delta"))
        moneyness = _number(row.get("moneyness"))
        oi = max(_number(row.get("open_interest")) or 0.0, 0.0)

        if iv is None:
            continue

        if delta is not None and 0.15 <= abs(delta) <= 0.35:
            distance = abs(abs(delta) - 0.25)
        elif (
            moneyness is not None
            and (
                (right == "put" and moneyness < 0.98)
                or (right == "call" and moneyness > 1.02)
            )
        ):
            distance = abs(abs(moneyness - 1.0) - 0.10)
        else:
            continue

        weight = (1.0 / (distance + 0.02)) * ((oi + 1.0) ** 0.25)
        candidates.append((iv, moneyness or 1.0, weight))

    return (
        _weighted_average((iv, weight) for iv, _, weight in candidates),
        _weighted_average(
            (moneyness, weight)
            for _, moneyness, weight in candidates
        ),
        len(candidates),
    )


def _classify_percentile(
    value: Optional[float],
    *,
    low: str,
    middle: str,
    high: str,
) -> Optional[str]:
    if value is None:
        return None

    if value <= 0.25:
        return low

    if value >= 0.75:
        return high

    return middle


def build_signalforge_rich_option_behavior(
    rows: Iterable[Mapping[str, Any]],
    *,
    prior_history: Sequence[Mapping[str, Any]] = (),
    asset_realized_volatility: Optional[float] = None,
    as_of_date: str | date | None = None,
    capability_contract: Mapping[str, bool] | None = None,
    mode: str = "historical_replay",
) -> dict[str, Any]:
    """Build one deterministic rich option-behavior record.

    Historical features use only ``prior_history`` entries strictly earlier
    than ``as_of_date``. The caller controls exact chain availability through
    ``capability_contract``.
    """

    capability_contract = dict(capability_contract or {})
    normalized = [_normalize_row(row) for row in rows]
    as_of = (
        as_of_date.isoformat()
        if isinstance(as_of_date, date)
        else _date_text(as_of_date)
    )

    symbols = {
        row["underlying_symbol"]
        for row in normalized
        if row["underlying_symbol"]
    }
    quote_dates = {
        row["quote_date"]
        for row in normalized
        if row["quote_date"]
    }

    blockers: list[str] = []

    if len(symbols) > 1:
        blockers.append("multiple_underlying_symbols")

    if as_of and any(
        quote_date > as_of
        for quote_date in quote_dates
    ):
        blockers.append("future_quote_row_detected")

    if as_of and any(
        _date_text(item.get("date")) is not None
        and _date_text(item.get("date")) >= as_of
        for item in prior_history
    ):
        blockers.append("non_prior_history_row_detected")

    if blockers:
        return {
            "artifact_type": "signalforge_rich_option_behavior",
            "schema_version": "rich_option_behavior.v1",
            "is_ready": False,
            "status": "blocked",
            "blocker_count": len(blockers),
            "blockers": blockers,
            "features": {
                field: None for field in RICH_OPTION_FEATURES
            },
            "availability": {
                field: "missing" for field in RICH_OPTION_FEATURES
            },
            "availability_counts": {
                "available": 0,
                "constrained": 0,
                "missing": len(RICH_OPTION_FEATURES),
            },
        }

    if not normalized:
        return {
            "artifact_type": "signalforge_rich_option_behavior",
            "schema_version": "rich_option_behavior.v1",
            "is_ready": False,
            "status": "missing_exact_option_chain",
            "blocker_count": 0,
            "blockers": [],
            "features": {
                field: None for field in RICH_OPTION_FEATURES
            },
            "availability": {
                field: "missing" for field in RICH_OPTION_FEATURES
            },
            "availability_counts": {
                "available": 0,
                "constrained": 0,
                "missing": len(RICH_OPTION_FEATURES),
            },
        }

    iv_values = [
        row["implied_volatility"]
        for row in normalized
        if row["implied_volatility"] is not None
    ]
    spread_values = [
        row["spread_pct"]
        for row in normalized
        if row["spread_pct"] is not None
    ]
    oi_values = [
        max(row["open_interest"] or 0.0, 0.0)
        for row in normalized
        if row["open_interest"] is not None
    ]
    volume_values = [
        max(row["volume"] or 0.0, 0.0)
        for row in normalized
        if row["volume"] is not None
    ]
    delta_values = [
        abs(row["delta"])
        for row in normalized
        if row["delta"] is not None
    ]

    atm_rows = [row for row in normalized if _atm(row)]
    atm_iv_values = [
        row["implied_volatility"]
        for row in atm_rows
        if row["implied_volatility"] is not None
    ]

    current_reference_iv = (
        _mean(atm_iv_values)
        or _mean(iv_values)
    )

    history = [
        item
        for item in prior_history
        if _date_text(item.get("date")) is not None
        and (
            as_of is None
            or _date_text(item.get("date")) < as_of
        )
    ]

    history_reference_iv = [
        _number(item.get("reference_iv"))
        for item in history
    ]
    history_reference_iv = [
        value
        for value in history_reference_iv
        if value is not None
    ]

    prior_1 = (
        history_reference_iv[-1]
        if len(history_reference_iv) >= 1
        else None
    )
    prior_5 = (
        history_reference_iv[-5]
        if len(history_reference_iv) >= 5
        else None
    )
    prior_20 = (
        history_reference_iv[-20]
        if len(history_reference_iv) >= 20
        else None
    )

    iv_rank_20 = _percentile(
        current_reference_iv,
        history_reference_iv[-20:],
    )
    iv_rank_full = _percentile(
        current_reference_iv,
        history_reference_iv,
    )
    iv_change_1 = (
        _safe_ratio(current_reference_iv, prior_1)
        if prior_1 not in {None, 0}
        else None
    )
    iv_change_5 = (
        _safe_ratio(current_reference_iv, prior_5)
        if prior_5 not in {None, 0}
        else None
    )
    iv_change_20 = (
        _safe_ratio(current_reference_iv, prior_20)
        if prior_20 not in {None, 0}
        else None
    )

    iv_change_1 = (
        iv_change_1 - 1.0
        if iv_change_1 is not None
        else None
    )
    iv_change_5 = (
        iv_change_5 - 1.0
        if iv_change_5 is not None
        else None
    )
    iv_change_20 = (
        iv_change_20 - 1.0
        if iv_change_20 is not None
        else None
    )

    if iv_change_1 is None:
        iv_expansion_state = "sample_limited"
    elif iv_change_1 >= 0.10:
        iv_expansion_state = "iv_expanding"
    elif iv_change_1 <= -0.10:
        iv_expansion_state = "iv_contracting"
    else:
        iv_expansion_state = "iv_stable"

    iv_level_state = _classify_percentile(
        iv_rank_20,
        low="iv_low_relative",
        middle="iv_mid_relative",
        high="iv_high_relative",
    )

    if iv_level_state is None and current_reference_iv is not None:
        if current_reference_iv < 0.25:
            iv_level_state = "iv_low_absolute"
        elif current_reference_iv < 0.45:
            iv_level_state = "iv_mid_absolute"
        else:
            iv_level_state = "iv_high_absolute"

    realized = _number(asset_realized_volatility)
    implied_realized_spread = (
        current_reference_iv - realized
        if current_reference_iv is not None
        and realized is not None
        else None
    )
    implied_realized_ratio = _safe_ratio(
        current_reference_iv,
        realized,
    )

    if implied_realized_spread is None:
        vrp_state = None
    elif implied_realized_spread >= 0.05:
        vrp_state = "implied_rich_to_realized"
    elif implied_realized_spread <= 0.0:
        vrp_state = "implied_compressed_to_realized"
    else:
        vrp_state = "implied_realized_balanced"

    put_atm_iv = _mean(
        [
            row["implied_volatility"]
            for row in atm_rows
            if row["option_right"] == "put"
            and row["implied_volatility"] is not None
        ]
    )
    call_atm_iv = _mean(
        [
            row["implied_volatility"]
            for row in atm_rows
            if row["option_right"] == "call"
            and row["implied_volatility"] is not None
        ]
    )
    put_call_atm_spread = (
        put_atm_iv - call_atm_iv
        if put_atm_iv is not None
        and call_atm_iv is not None
        else None
    )

    put_25d_iv, put_25d_moneyness, put_25d_count = _wing_25d(
        normalized,
        "put",
    )
    call_25d_iv, call_25d_moneyness, call_25d_count = _wing_25d(
        normalized,
        "call",
    )
    put_call_25d_skew = (
        put_25d_iv - call_25d_iv
        if put_25d_iv is not None
        and call_25d_iv is not None
        else None
    )

    downside_skew_slope = (
        (put_25d_iv - put_atm_iv)
        / abs(put_25d_moneyness - 1.0)
        if put_25d_iv is not None
        and put_atm_iv is not None
        and put_25d_moneyness is not None
        and put_25d_moneyness != 1.0
        else None
    )
    upside_skew_slope = (
        (call_25d_iv - call_atm_iv)
        / abs(call_25d_moneyness - 1.0)
        if call_25d_iv is not None
        and call_atm_iv is not None
        and call_25d_moneyness is not None
        and call_25d_moneyness != 1.0
        else None
    )

    skew_reference = (
        put_call_25d_skew
        if put_call_25d_skew is not None
        else put_call_atm_spread
    )

    if skew_reference is None:
        skew_state = None
    elif skew_reference >= 0.02:
        skew_state = "put_skew_rich"
    elif skew_reference <= -0.02:
        skew_state = "call_skew_rich"
    else:
        skew_state = "skew_balanced"

    expiration_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for row in normalized:
        expiration = row["expiration"]
        dte = row["dte"]

        if expiration and dte is not None and dte >= 0:
            expiration_rows[expiration].append(row)

    term_points: list[tuple[str, float, float]] = []

    for expiration, exp_rows in expiration_rows.items():
        exp_dtes = [
            row["dte"]
            for row in exp_rows
            if row["dte"] is not None
        ]
        exp_atm_iv = [
            row["implied_volatility"]
            for row in exp_rows
            if _atm(row)
            and row["implied_volatility"] is not None
        ]
        exp_all_iv = [
            row["implied_volatility"]
            for row in exp_rows
            if row["implied_volatility"] is not None
        ]
        exp_iv = _mean(exp_atm_iv) or _mean(exp_all_iv)
        exp_dte = _median(exp_dtes)

        if exp_iv is not None and exp_dte is not None:
            term_points.append((expiration, exp_dte, exp_iv))

    term_points.sort(key=lambda item: (item[1], item[0]))

    front = term_points[0] if len(term_points) >= 1 else None
    back = term_points[1] if len(term_points) >= 2 else None
    third = term_points[2] if len(term_points) >= 3 else None

    front_back_spread = (
        front[2] - back[2]
        if front is not None and back is not None
        else None
    )
    term_slope = (
        (back[2] - front[2]) / (back[1] - front[1])
        if front is not None
        and back is not None
        and back[1] != front[1]
        else None
    )
    term_curvature = None

    if (
        front is not None
        and back is not None
        and third is not None
        and back[1] != front[1]
        and third[1] != back[1]
    ):
        slope_1 = (back[2] - front[2]) / (back[1] - front[1])
        slope_2 = (third[2] - back[2]) / (third[1] - back[1])
        term_curvature = slope_2 - slope_1

    forward_vol = None

    if (
        front is not None
        and back is not None
        and back[1] > front[1]
    ):
        forward_variance = (
            (back[2] ** 2) * back[1]
            - (front[2] ** 2) * front[1]
        ) / (back[1] - front[1])

        if forward_variance >= 0:
            forward_vol = math.sqrt(forward_variance)

    if front_back_spread is None:
        term_shape = None
    elif front_back_spread >= 0.01:
        term_shape = "backwardation"
    elif front_back_spread <= -0.01:
        term_shape = "contango"
    else:
        term_shape = "flat_term_structure"

    valid_quote_count = sum(
        row["bid"] is not None
        and row["ask"] is not None
        and row["ask"] >= row["bid"] >= 0
        for row in normalized
    )
    greek_complete_count = sum(
        all(
            row[field] is not None
            for field in ("delta", "gamma", "theta", "vega")
        )
        for row in normalized
    )

    total_oi = sum(oi_values)
    total_volume = sum(volume_values)
    call_oi = sum(
        max(row["open_interest"] or 0.0, 0.0)
        for row in normalized
        if row["option_right"] == "call"
    )
    put_oi = sum(
        max(row["open_interest"] or 0.0, 0.0)
        for row in normalized
        if row["option_right"] == "put"
    )
    call_volume = sum(
        max(row["volume"] or 0.0, 0.0)
        for row in normalized
        if row["option_right"] == "call"
    )
    put_volume = sum(
        max(row["volume"] or 0.0, 0.0)
        for row in normalized
        if row["option_right"] == "put"
    )

    median_spread = _median(spread_values)

    if median_spread is None:
        spread_state = None
    elif median_spread <= 0.08:
        spread_state = "tight_spreads"
    elif median_spread <= 0.20:
        spread_state = "moderate_spreads"
    else:
        spread_state = "wide_spreads"

    if (
        median_spread is not None
        and median_spread <= 0.10
        and total_oi >= 500
        and total_volume >= 50
    ):
        liquidity_state = "liquid"
    elif (
        median_spread is not None
        and median_spread <= 0.20
        and total_oi >= 100
    ):
        liquidity_state = "moderate_liquidity"
    else:
        liquidity_state = "illiquid_or_sparse"

    recent_history = history[-20:]
    historical_spreads = [
        _number(item.get("average_spread_pct"))
        for item in recent_history
    ]
    historical_spreads = [
        value for value in historical_spreads
        if value is not None
    ]
    historical_oi = [
        _number(item.get("total_open_interest"))
        for item in recent_history
    ]
    historical_oi = [
        value for value in historical_oi
        if value is not None
    ]
    historical_volume = [
        _number(item.get("total_volume"))
        for item in recent_history
    ]
    historical_volume = [
        value for value in historical_volume
        if value is not None
    ]

    if len(recent_history) < 5:
        liquidity_persistence = "sample_limited"
    else:
        score = 0
        spread_baseline = _median(historical_spreads)
        oi_baseline = _median(historical_oi)
        volume_baseline = _median(historical_volume)

        if (
            median_spread is not None
            and spread_baseline not in {None, 0}
        ):
            if median_spread <= 0.80 * spread_baseline:
                score += 1
            elif median_spread >= 1.25 * spread_baseline:
                score -= 1

        if oi_baseline not in {None, 0}:
            if total_oi >= 1.25 * oi_baseline:
                score += 1
            elif total_oi <= 0.75 * oi_baseline:
                score -= 1

        if volume_baseline not in {None, 0}:
            if total_volume >= 1.25 * volume_baseline:
                score += 1
            elif total_volume <= 0.75 * volume_baseline:
                score -= 1

        if score >= 2:
            liquidity_persistence = "liquidity_improving"
        elif score <= -2:
            liquidity_persistence = "liquidity_deteriorating"
        else:
            liquidity_persistence = "liquidity_stable"

    expiration_count = len(expiration_rows)
    strike_count = len(
        {
            row["strike"]
            for row in normalized
            if row["strike"] is not None
        }
    )

    if expiration_count >= 3:
        expiration_depth_state = "deep_expiration_set"
    elif expiration_count == 2:
        expiration_depth_state = "adequate_expiration_set"
    elif expiration_count == 1:
        expiration_depth_state = "single_expiration"
    else:
        expiration_depth_state = "no_expiration_depth"

    if strike_count >= 10:
        strike_depth_state = "deep_strike_set"
    elif strike_count >= 5:
        strike_depth_state = "adequate_strike_set"
    elif strike_count >= 1:
        strike_depth_state = "sparse_strike_set"
    else:
        strike_depth_state = "no_strike_depth"

    delta_balance = _weighted_average(
        (
            row["delta"],
            max(row["open_interest"] or 0.0, 0.0) + 1.0,
        )
        for row in normalized
        if row["delta"] is not None
    )

    gamma_by_strike: dict[float, float] = defaultdict(float)
    gamma_total = 0.0

    for row in normalized:
        gamma = row["gamma"]
        strike = row["strike"]
        oi = max(row["open_interest"] or 0.0, 0.0)
        spot = row["underlying_price"]

        if (
            gamma is None
            or strike is None
            or spot in {None, 0}
        ):
            continue

        exposure = abs(gamma) * oi * (spot ** 2)
        gamma_by_strike[strike] += exposure
        gamma_total += exposure

    gamma_shares = (
        [
            value / gamma_total
            for value in gamma_by_strike.values()
            if value > 0
        ]
        if gamma_total > 0
        else []
    )
    gamma_top_share = max(gamma_shares) if gamma_shares else None
    gamma_hhi = (
        sum(share ** 2 for share in gamma_shares)
        if gamma_shares
        else None
    )

    if gamma_hhi is None:
        gamma_state = None
    elif (
        gamma_hhi >= 0.25
        or (gamma_top_share or 0.0) >= 0.50
    ):
        gamma_state = "gamma_concentrated"
    elif gamma_hhi >= 0.10:
        gamma_state = "gamma_moderately_concentrated"
    else:
        gamma_state = "gamma_diffuse"

    theta_weighted = _weighted_average(
        (
            row["theta"],
            max(row["open_interest"] or 0.0, 0.0) + 1.0,
        )
        for row in normalized
        if row["theta"] is not None
    )
    theta_abs_weighted = _weighted_average(
        (
            abs(row["theta"]),
            max(row["open_interest"] or 0.0, 0.0) + 1.0,
        )
        for row in normalized
        if row["theta"] is not None
    )
    vega_weighted = _weighted_average(
        (
            row["vega"],
            max(row["open_interest"] or 0.0, 0.0) + 1.0,
        )
        for row in normalized
        if row["vega"] is not None
    )
    vega_abs_weighted = _weighted_average(
        (
            abs(row["vega"]),
            max(row["open_interest"] or 0.0, 0.0) + 1.0,
        )
        for row in normalized
        if row["vega"] is not None
    )

    theta_history = [
        _number(item.get("theta_abs_oi_weighted"))
        for item in recent_history
    ]
    theta_history = [
        value for value in theta_history
        if value is not None
    ]
    vega_history = [
        _number(item.get("vega_abs_oi_weighted"))
        for item in recent_history
    ]
    vega_history = [
        value for value in vega_history
        if value is not None
    ]

    theta_percentile = _percentile(
        theta_abs_weighted,
        theta_history,
    )
    vega_percentile = _percentile(
        vega_abs_weighted,
        vega_history,
    )

    theta_state = _classify_percentile(
        theta_percentile,
        low="theta_sensitivity_low",
        middle="theta_sensitivity_normal",
        high="theta_sensitivity_high",
    )
    vega_state = _classify_percentile(
        vega_percentile,
        low="vega_sensitivity_low",
        middle="vega_sensitivity_normal",
        high="vega_sensitivity_high",
    )

    if theta_state is None:
        theta_state = "sample_limited"

    if vega_state is None:
        vega_state = "sample_limited"

    iv_mean = _mean(iv_values)
    iv_stddev = (
        statistics.pstdev(iv_values)
        if len(iv_values) >= 2
        else 0.0 if iv_values else None
    )
    iv_range = (
        max(iv_values) - min(iv_values)
        if iv_values
        else None
    )
    surface_score = _safe_ratio(iv_stddev, iv_mean)

    if surface_score is None:
        surface_state = None
    elif surface_score >= 0.35:
        surface_state = "surface_dislocation_high"
    elif surface_score >= 0.20:
        surface_state = "surface_dislocation_moderate"
    else:
        surface_state = "surface_dislocation_low"

    features: dict[str, Any] = {
        "contract_row_count": len(normalized),
        "expiration_count": expiration_count,
        "strike_count": strike_count,
        "call_contract_count": sum(
            row["option_right"] == "call"
            for row in normalized
        ),
        "put_contract_count": sum(
            row["option_right"] == "put"
            for row in normalized
        ),
        "valid_quote_rate": valid_quote_count / len(normalized),
        "greek_complete_rate": greek_complete_count / len(normalized),
        "average_implied_volatility": iv_mean,
        "median_implied_volatility": _median(iv_values),
        "atm_implied_volatility": current_reference_iv,
        "atm_contract_count": len(atm_iv_values),
        "iv_stddev": iv_stddev,
        "iv_range": iv_range,
        "iv_coefficient_of_variation": surface_score,
        "iv_rank_percentile_20": iv_rank_20,
        "iv_rank_percentile_full": iv_rank_full,
        "iv_change_1": iv_change_1,
        "iv_change_5": iv_change_5,
        "iv_change_20": iv_change_20,
        "iv_expansion_state": iv_expansion_state,
        "iv_level_state": iv_level_state,
        "realized_volatility": realized,
        "implied_realized_spread": implied_realized_spread,
        "implied_realized_ratio": implied_realized_ratio,
        "volatility_risk_premium_state": vrp_state,
        "put_atm_iv": put_atm_iv,
        "call_atm_iv": call_atm_iv,
        "put_call_atm_iv_spread": put_call_atm_spread,
        "put_25d_iv": put_25d_iv,
        "call_25d_iv": call_25d_iv,
        "put_call_25d_skew": put_call_25d_skew,
        "downside_skew_slope": downside_skew_slope,
        "upside_skew_slope": upside_skew_slope,
        "skew_state": skew_state,
        "skew_contract_count": put_25d_count + call_25d_count,
        "front_expiration": front[0] if front else None,
        "back_expiration": back[0] if back else None,
        "front_dte": front[1] if front else None,
        "back_dte": back[1] if back else None,
        "front_atm_iv": front[2] if front else None,
        "back_atm_iv": back[2] if back else None,
        "front_back_iv_spread": front_back_spread,
        "term_structure_slope_per_day": term_slope,
        "term_structure_curvature": term_curvature,
        "forward_volatility_annualized": forward_vol,
        "term_structure_shape": term_shape,
        "term_expiration_count": len(term_points),
        "average_spread_pct": _mean(spread_values),
        "median_spread_pct": median_spread,
        "p90_spread_pct": _p90(spread_values),
        "tight_spread_contract_rate": (
            sum(value <= 0.10 for value in spread_values)
            / len(spread_values)
            if spread_values
            else None
        ),
        "average_open_interest": _mean(oi_values),
        "median_open_interest": _median(oi_values),
        "total_open_interest": total_oi,
        "average_volume": _mean(volume_values),
        "median_volume": _median(volume_values),
        "total_volume": total_volume,
        "volume_open_interest_ratio": _safe_ratio(
            total_volume,
            total_oi,
        ),
        "put_call_open_interest_ratio": _safe_ratio(
            put_oi,
            call_oi,
        ),
        "put_call_volume_ratio": _safe_ratio(
            put_volume,
            call_volume,
        ),
        "liquidity_state": liquidity_state,
        "spread_state": spread_state,
        "liquidity_persistence_state": liquidity_persistence,
        "expiration_depth_state": expiration_depth_state,
        "strike_depth_state": strike_depth_state,
        "average_abs_delta": _mean(delta_values),
        "delta_balance": delta_balance,
        "gamma_oi_total": gamma_total,
        "gamma_top_strike_share": gamma_top_share,
        "gamma_hhi": gamma_hhi,
        "gamma_concentration_state": gamma_state,
        "theta_oi_weighted": theta_weighted,
        "theta_abs_oi_weighted": theta_abs_weighted,
        "theta_sensitivity_percentile_20": theta_percentile,
        "theta_sensitivity_state": theta_state,
        "vega_oi_weighted": vega_weighted,
        "vega_abs_oi_weighted": vega_abs_weighted,
        "vega_sensitivity_percentile_20": vega_percentile,
        "vega_sensitivity_state": vega_state,
        "surface_dislocation_score": surface_score,
        "surface_dislocation_state": surface_state,
    }

    for feature, capability in FEATURE_CAPABILITY_MAP.items():
        if capability in capability_contract:
            ready = bool(capability_contract[capability])

            if not ready:
                features[feature] = None

    availability = {
        field: _state_for_value(features.get(field))
        for field in RICH_OPTION_FEATURES
    }

    return {
        "artifact_type": "signalforge_rich_option_behavior",
        "schema_version": "rich_option_behavior.v1",
        "is_ready": True,
        "status": "ready",
        "blocker_count": 0,
        "blockers": [],
        "mode": mode,
        "symbol": next(iter(symbols), None),
        "decision_date": as_of or next(iter(quote_dates), None),
        "feature_count": len(RICH_OPTION_FEATURES),
        "features": features,
        "availability": availability,
        "availability_counts": {
            "available": sum(
                state == "available"
                for state in availability.values()
            ),
            "constrained": sum(
                state == "constrained"
                for state in availability.values()
            ),
            "missing": sum(
                state == "missing"
                for state in availability.values()
            ),
        },
    }
