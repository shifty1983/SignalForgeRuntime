"""Forecast-conditioned bounded candidate generator.

Prospective SignalForge Construction/Search core.

This module:
- consumes normalized option contracts plus the five-horizon Forecast bundle,
- builds bounded expiry and strike pools,
- generates candidates lazily through Construction-native topology operators,
- enforces hard search budgets before/while generation,
- does not use Strategy Family Eligibility or historical expectancy.

It does NOT perform final economic ranking, fill modeling, portfolio selection,
or historical replay.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, deque
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterator, Mapping, Sequence

from .search_topology_registry import (
    MAX_CANDIDATES_GLOBAL,
    MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST,
    MAX_CANDIDATES_PER_REQUEST,
    operator_ids,
    operator_record,
)
from .opportunity_search_context import operator_schedule_order
from signalforge.engines.construction.opportunity_scheduler import (
    OpportunitySchedulingContext,
    schedule_operator_ids,
)

GENERATOR_VERSION = "1.0.443"
TOPOLOGY_REGISTRY_SHA256 = "e9adb3c7b3cb0ee00f6a2fe9c2bc3a5b153791608f1725929df5081aa7c375f8"
HARD_CAP_POLICY_SHA256 = "6b75ae1bcdc39cf661f4aa3c34852431cfe4670e3bb006c4f3e63f02e3364491"

FORECAST_HORIZONS = (5, 10, 20, 40, 60)

MAX_EXPIRY_ANCHORS_PER_HORIZON = 2
MAX_UNIQUE_EXPIRIES_PER_REQUEST = 10
MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST = 10
MAX_STRIKES_PER_RIGHT_PER_EXPIRY = 24
MAX_PARTNER_STRIKES_PER_ANCHOR = 4

MOVE_UNIT_TARGETS = (-2.0, -1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0)
ABS_DELTA_TARGETS = (0.10, 0.20, 0.25, 0.30, 0.40, 0.50)

EXPECTED_OPERATOR_IDS = (
    "bear_call_credit_spread",
    "bear_put_debit_spread",
    "bull_call_debit_spread",
    "bull_put_credit_spread",
    "call_calendar",
    "long_call",
    "long_put",
    "long_straddle",
    "long_strangle",
    "put_calendar",
    "call_diagonal",
    "iron_butterfly",
    "iron_condor",
    "long_call_butterfly",
    "long_put_butterfly",
    "put_diagonal",
)


@dataclass
class GenerationBudget:
    global_remaining: int = MAX_CANDIDATES_GLOBAL

    def consume(self) -> bool:
        if self.global_remaining <= 0:
            return False
        self.global_remaining -= 1
        return True


def _first(row: Mapping[str, Any], names: Sequence[str]) -> Any:
    for name in names:
        if name in row:
            value = row.get(name)
            if value is not None and not (
                isinstance(value, str) and not value.strip()
            ):
                return value
    return None


def _float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except Exception:
        return None
    return number if math.isfinite(number) else None


def _iso_date(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if len(text) < 10:
        return None
    candidate = text[:10]
    try:
        return date.fromisoformat(candidate).isoformat()
    except Exception:
        return None


def _right(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in {"c", "call", "calls"}:
        return "call"
    if text in {"p", "put", "puts"}:
        return "put"
    return None


def canonical_contract_id(
    symbol: str,
    expiration: str,
    right: str,
    strike: float,
) -> str:
    return f"{symbol}|{expiration}|{right}|{strike:.8f}"


def normalize_contract(
    row: Mapping[str, Any],
    *,
    decision_date: str,
    expected_symbol: str | None = None,
) -> dict[str, Any]:
    symbol = str(
        _first(row, ("symbol", "underlying_symbol")) or ""
    ).strip().upper()
    expiration = _iso_date(
        _first(row, ("expiration", "expiration_date"))
    )
    right = _right(
        _first(row, ("right", "option_type"))
    )
    strike = _float(row.get("strike"))
    spot = _float(
        _first(
            row,
            (
                "underlying_price",
                "underlying_last",
                "underlying_close",
                "underlying_mark",
                "underlying_mid",
                "spot",
                "spot_price",
                "stock_price",
            ),
        )
    )
    delta = _float(row.get("delta"))

    if not symbol:
        raise ValueError("contract symbol missing")
    if expected_symbol and symbol != expected_symbol.upper():
        raise ValueError(
            f"contract symbol mismatch: {symbol} != {expected_symbol.upper()}"
        )
    if expiration is None:
        raise ValueError("contract expiration missing/invalid")
    if right not in {"call", "put"}:
        raise ValueError("contract right missing/invalid")
    if strike is None or strike <= 0:
        raise ValueError("contract strike missing/nonpositive")
    if spot is None or spot <= 0:
        raise ValueError("underlying spot missing/nonpositive")
    if delta is None:
        raise ValueError("delta missing/nonfinite")

    decision = date.fromisoformat(decision_date)
    expiry = date.fromisoformat(expiration)
    dte = (expiry - decision).days

    if dte < 0:
        raise ValueError("expired contract")

    return {
        "contract_id": canonical_contract_id(
            symbol,
            expiration,
            right,
            strike,
        ),
        "symbol": symbol,
        "decision_date": decision_date,
        "expiration": expiration,
        "dte": dte,
        "right": right,
        "strike": strike,
        "underlying_price": spot,
        "delta": delta,
        "raw": dict(row),
    }


def _leaf_values(obj: Any, leaf_name: str) -> list[Any]:
    out: list[Any] = []

    if isinstance(obj, Mapping):
        for key, value in obj.items():
            if str(key).lower() == leaf_name.lower():
                out.append(value)
            if isinstance(value, Mapping):
                out.extend(
                    _leaf_values(value, leaf_name)
                )
    return out


def _numeric_leaf(
    obj: Mapping[str, Any],
    leaf_name: str,
) -> float | None:
    for value in _leaf_values(obj, leaf_name):
        number = _float(value)
        if number is not None:
            return number
    return None


def normalize_forecast_bundle(
    rows: Sequence[Mapping[str, Any]],
) -> dict[int, dict[str, float | None]]:
    out: dict[int, dict[str, float | None]] = {}

    for row in rows:
        horizon_raw = (
            row.get("horizon_days")
            if "horizon_days" in row
            else row.get("horizon")
        )

        try:
            horizon = int(horizon_raw)
        except Exception as exc:
            raise ValueError(
                f"invalid Forecast horizon: {horizon_raw}"
            ) from exc

        if horizon not in FORECAST_HORIZONS:
            raise ValueError(
                f"unexpected Forecast horizon: {horizon}"
            )
        if horizon in out:
            raise ValueError(
                f"duplicate Forecast horizon: {horizon}"
            )

        out[horizon] = {
            "probability_up":
                _numeric_leaf(row, "probability_up"),
            "expected_return":
                _numeric_leaf(row, "expected_return"),
            "expected_absolute_move":
                _numeric_leaf(row, "expected_absolute_move"),
            "upside_tail":
                _numeric_leaf(row, "upside_tail"),
            "downside_tail":
                _numeric_leaf(row, "downside_tail"),
            "drawdown_before_upside":
                _numeric_leaf(row, "drawdown_before_upside"),
        }

    if tuple(sorted(out)) != FORECAST_HORIZONS:
        raise ValueError(
            f"Forecast bundle horizons mismatch: {sorted(out)}"
        )

    if any(
        out[h]["expected_absolute_move"] is None
        for h in FORECAST_HORIZONS
    ):
        raise ValueError(
            "expected_absolute_move missing from Forecast bundle"
        )

    return out


def select_expiry_anchors(
    contracts: Sequence[Mapping[str, Any]],
) -> tuple[int, ...]:
    dtes = sorted({
        int(contract["dte"])
        for contract in contracts
    })

    if not dtes:
        return ()

    selected: list[int] = []

    for horizon in FORECAST_HORIZONS:
        earlier = [
            dte
            for dte in dtes
            if dte <= horizon
        ]
        later = [
            dte
            for dte in dtes
            if dte >= horizon
        ]

        if earlier:
            selected.append(max(earlier))
        if later:
            selected.append(min(later))

    deduped: list[int] = []

    for dte in selected:
        if dte not in deduped:
            deduped.append(dte)

    return tuple(
        deduped[:MAX_UNIQUE_EXPIRIES_PER_REQUEST]
    )


def select_ordered_expiry_pairs(
    expiry_dtes: Sequence[int],
) -> tuple[tuple[int, int], ...]:
    available = sorted(set(int(x) for x in expiry_dtes))
    candidates = []

    for i, front_h in enumerate(FORECAST_HORIZONS):
        for back_h in FORECAST_HORIZONS[i + 1:]:
            best = None

            for front in available:
                for back in available:
                    if front >= back:
                        continue

                    score = (
                        abs(front - front_h)
                        + abs(back - back_h),
                        abs(front - front_h),
                        abs(back - back_h),
                        front,
                        back,
                    )

                    if best is None or score < best[0]:
                        best = (score, (front, back))

            if best is not None:
                candidates.append(best)

    candidates.sort(
        key=lambda item: item[0]
    )

    out: list[tuple[int, int]] = []

    for _, pair in candidates:
        if pair not in out:
            out.append(pair)
        if len(out) >= MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST:
            break

    return tuple(out)


def _nearest_forecast_horizon(dte: int) -> int:
    return min(
        FORECAST_HORIZONS,
        key=lambda h: (abs(h - dte), h),
    )


def _contract_coordinate(
    contract: Mapping[str, Any],
    expected_move: float,
) -> dict[str, float]:
    spot = float(contract["underlying_price"])
    strike = float(contract["strike"])
    log_moneyness = math.log(strike / spot)

    if expected_move > 0:
        move_units = log_moneyness / expected_move
    elif log_moneyness == 0:
        move_units = 0.0
    else:
        move_units = math.copysign(
            float("inf"),
            log_moneyness,
        )

    return {
        "log_moneyness": log_moneyness,
        "move_units": move_units,
        "abs_delta": abs(float(contract["delta"])),
    }


def select_strike_pool(
    contracts: Sequence[Mapping[str, Any]],
    *,
    dte: int,
    right: str,
    forecast: Mapping[int, Mapping[str, float | None]],
) -> tuple[dict[str, Any], ...]:
    eligible = [
        dict(contract)
        for contract in contracts
        if int(contract["dte"]) == int(dte)
        and str(contract["right"]) == right
    ]

    if not eligible:
        return ()

    horizon = _nearest_forecast_horizon(dte)
    expected_move = float(
        forecast[horizon]["expected_absolute_move"] or 0.0
    )

    enriched = []

    for contract in eligible:
        enriched.append({
            **contract,
            "search_coordinate":
                _contract_coordinate(
                    contract,
                    expected_move,
                ),
            "forecast_anchor_horizon":
                horizon,
        })

    anchor_lists: list[list[dict[str, Any]]] = []

    anchor_lists.append(
        sorted(
            enriched,
            key=lambda c: (
                abs(c["search_coordinate"]["log_moneyness"]),
                c["strike"],
                c["contract_id"],
            ),
        )
    )

    for target in MOVE_UNIT_TARGETS:
        anchor_lists.append(
            sorted(
                enriched,
                key=lambda c, target=target: (
                    abs(
                        c["search_coordinate"]["move_units"]
                        - target
                    ),
                    abs(
                        c["search_coordinate"]["log_moneyness"]
                    ),
                    c["strike"],
                    c["contract_id"],
                ),
            )
        )

    for target in ABS_DELTA_TARGETS:
        anchor_lists.append(
            sorted(
                enriched,
                key=lambda c, target=target: (
                    abs(
                        c["search_coordinate"]["abs_delta"]
                        - target
                    ),
                    abs(
                        c["search_coordinate"]["log_moneyness"]
                    ),
                    c["strike"],
                    c["contract_id"],
                ),
            )
        )

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    cursor = [0] * len(anchor_lists)

    while len(selected) < MAX_STRIKES_PER_RIGHT_PER_EXPIRY:
        progressed = False

        for idx, ranking in enumerate(anchor_lists):
            while cursor[idx] < len(ranking):
                contract = ranking[cursor[idx]]
                cursor[idx] += 1

                if contract["contract_id"] in seen:
                    continue

                selected.append(contract)
                seen.add(contract["contract_id"])
                progressed = True
                break

            if len(selected) >= MAX_STRIKES_PER_RIGHT_PER_EXPIRY:
                break

        if not progressed:
            break

    return tuple(selected)


def build_bounded_contract_pools(
    raw_contracts: Sequence[Mapping[str, Any]],
    *,
    symbol: str,
    decision_date: str,
    forecast_bundle: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    contracts = tuple(
        normalize_contract(
            row,
            decision_date=decision_date,
            expected_symbol=symbol,
        )
        for row in raw_contracts
    )

    ids = [
        contract["contract_id"]
        for contract in contracts
    ]

    if len(ids) != len(set(ids)):
        raise ValueError(
            "duplicate canonical contract IDs in request universe"
        )

    forecast = normalize_forecast_bundle(
        forecast_bundle
    )

    expiry_dtes = select_expiry_anchors(
        contracts
    )
    expiry_pairs = select_ordered_expiry_pairs(
        expiry_dtes
    )

    strike_pools = {}

    for dte in expiry_dtes:
        for right in ("call", "put"):
            strike_pools[(dte, right)] = select_strike_pool(
                contracts,
                dte=dte,
                right=right,
                forecast=forecast,
            )

    return {
        "symbol": symbol.upper(),
        "decision_date": decision_date,
        "forecast": forecast,
        "expiry_dtes": expiry_dtes,
        "ordered_expiry_pairs": expiry_pairs,
        "strike_pools": strike_pools,
        "raw_contract_count": len(contracts),
        "bounded_contract_reference_count": sum(
            len(pool)
            for pool in strike_pools.values()
        ),
    }


def _candidate_key(
    operator_id: str,
    legs: Sequence[Mapping[str, Any]],
) -> str:
    payload = {
        "operator_id": operator_id,
        "legs": [
            {
                "contract_id": leg["contract_id"],
                "side": leg["side"],
                "quantity": leg.get("quantity", 1),
            }
            for leg in legs
        ],
    }

    raw = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        raw.encode("utf-8")
    ).hexdigest()


def _emit_candidate(
    operator_id: str,
    legs: Sequence[Mapping[str, Any]],
    *,
    search_context: Mapping[str, Any],
) -> dict[str, Any]:
    candidate_legs = [
        {
            "contract_id": leg["contract_id"],
            "symbol": leg["symbol"],
            "expiration": leg["expiration"],
            "dte": leg["dte"],
            "right": leg["right"],
            "strike": leg["strike"],
            "side": leg["side"],
            "quantity": int(leg.get("quantity", 1)),
        }
        for leg in legs
    ]

    return {
        "candidate_key":
            _candidate_key(operator_id, candidate_legs),
        "operator_id":
            operator_id,
        "legs":
            candidate_legs,
        "search_context":
            dict(search_context),
        "economic_score":
            None,
        "execution_adjusted_score":
            None,
        "historical_expectancy_score":
            None,
    }


def _with_side(
    contract: Mapping[str, Any],
    side: str,
    quantity: int = 1,
) -> dict[str, Any]:
    return {
        **dict(contract),
        "side": side,
        "quantity": quantity,
    }


def _nearest_partners(
    anchor: Mapping[str, Any],
    candidates: Sequence[Mapping[str, Any]],
    *,
    predicate,
) -> tuple[dict[str, Any], ...]:
    eligible = [
        dict(candidate)
        for candidate in candidates
        if candidate["contract_id"] != anchor["contract_id"]
        and predicate(candidate)
    ]

    eligible.sort(
        key=lambda c: (
            abs(float(c["strike"]) - float(anchor["strike"])),
            abs(
                c["search_coordinate"]["log_moneyness"]
                - anchor["search_coordinate"]["log_moneyness"]
            ),
            c["strike"],
            c["contract_id"],
        )
    )

    return tuple(
        eligible[:MAX_PARTNER_STRIKES_PER_ANCHOR]
    )


def _single_leg_iter(
    operator_id: str,
    pools: Mapping[str, Any],
    right: str,
) -> Iterator[dict[str, Any]]:
    for dte in pools["expiry_dtes"]:
        for contract in pools["strike_pools"].get(
            (dte, right),
            (),
        ):
            yield _emit_candidate(
                operator_id,
                [_with_side(contract, "long")],
                search_context={"dte": dte},
            )


def _vertical_iter(
    operator_id: str,
    pools: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    record = operator_record(operator_id)
    right = record["rights"][0]
    relation = record["strike_relation"]

    for dte in pools["expiry_dtes"]:
        strike_pool = pools["strike_pools"].get(
            (dte, right),
            (),
        )

        for lower in strike_pool:
            uppers = _nearest_partners(
                lower,
                strike_pool,
                predicate=lambda c: c["strike"] > lower["strike"],
            )

            for upper in uppers:
                if relation == "LOWER_LONG_HIGHER_SHORT":
                    legs = [
                        _with_side(lower, "long"),
                        _with_side(upper, "short"),
                    ]
                elif relation == "LOWER_SHORT_HIGHER_LONG":
                    legs = [
                        _with_side(lower, "short"),
                        _with_side(upper, "long"),
                    ]
                else:
                    raise ValueError(
                        f"unsupported vertical relation: {relation}"
                    )

                yield _emit_candidate(
                    operator_id,
                    legs,
                    search_context={"dte": dte},
                )


def _calendar_iter(
    operator_id: str,
    pools: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    right = operator_record(operator_id)["rights"][0]

    for front_dte, back_dte in pools["ordered_expiry_pairs"]:
        front = pools["strike_pools"].get(
            (front_dte, right),
            (),
        )
        back = pools["strike_pools"].get(
            (back_dte, right),
            (),
        )

        back_by_strike = {
            float(contract["strike"]): contract
            for contract in back
        }

        for front_contract in front:
            back_contract = back_by_strike.get(
                float(front_contract["strike"])
            )

            if back_contract is None:
                continue

            yield _emit_candidate(
                operator_id,
                [
                    _with_side(front_contract, "short"),
                    _with_side(back_contract, "long"),
                ],
                search_context={
                    "front_dte": front_dte,
                    "back_dte": back_dte,
                },
            )


def _diagonal_iter(
    operator_id: str,
    pools: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    right = operator_record(operator_id)["rights"][0]

    for front_dte, back_dte in pools["ordered_expiry_pairs"]:
        front = pools["strike_pools"].get(
            (front_dte, right),
            (),
        )
        back = pools["strike_pools"].get(
            (back_dte, right),
            (),
        )

        for front_contract in front:
            ranked = sorted(
                (
                    c
                    for c in back
                    if float(c["strike"])
                    != float(front_contract["strike"])
                ),
                key=lambda c: (
                    abs(
                        float(c["strike"])
                        - float(front_contract["strike"])
                    ),
                    c["strike"],
                    c["contract_id"],
                ),
            )

            for back_contract in ranked[
                :MAX_PARTNER_STRIKES_PER_ANCHOR
            ]:
                yield _emit_candidate(
                    operator_id,
                    [
                        _with_side(front_contract, "short"),
                        _with_side(back_contract, "long"),
                    ],
                    search_context={
                        "front_dte": front_dte,
                        "back_dte": back_dte,
                    },
                )


def _straddle_iter(
    operator_id: str,
    pools: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    for dte in pools["expiry_dtes"]:
        calls = pools["strike_pools"].get(
            (dte, "call"),
            (),
        )
        puts = pools["strike_pools"].get(
            (dte, "put"),
            (),
        )

        call_by_strike = {
            float(c["strike"]): c
            for c in calls
        }

        for put in puts:
            call = call_by_strike.get(
                float(put["strike"])
            )
            if call is None:
                continue

            yield _emit_candidate(
                operator_id,
                [
                    _with_side(put, "long"),
                    _with_side(call, "long"),
                ],
                search_context={"dte": dte},
            )


def _strangle_iter(
    operator_id: str,
    pools: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    for dte in pools["expiry_dtes"]:
        calls = pools["strike_pools"].get(
            (dte, "call"),
            (),
        )
        puts = pools["strike_pools"].get(
            (dte, "put"),
            (),
        )

        for put in puts:
            calls_above = _nearest_partners(
                put,
                calls,
                predicate=lambda c: c["strike"] > put["strike"],
            )

            for call in calls_above:
                yield _emit_candidate(
                    operator_id,
                    [
                        _with_side(put, "long"),
                        _with_side(call, "long"),
                    ],
                    search_context={"dte": dte},
                )


def _butterfly_iter(
    operator_id: str,
    pools: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    right = operator_record(operator_id)["rights"][0]

    for dte in pools["expiry_dtes"]:
        strike_pool = pools["strike_pools"].get(
            (dte, right),
            (),
        )

        for center in strike_pool:
            lowers = _nearest_partners(
                center,
                strike_pool,
                predicate=lambda c: c["strike"] < center["strike"],
            )
            uppers = _nearest_partners(
                center,
                strike_pool,
                predicate=lambda c: c["strike"] > center["strike"],
            )

            for lower, upper in zip(lowers, uppers):
                yield _emit_candidate(
                    operator_id,
                    [
                        _with_side(lower, "long"),
                        _with_side(center, "short", 2),
                        _with_side(upper, "long"),
                    ],
                    search_context={"dte": dte},
                )


def _iron_butterfly_iter(
    operator_id: str,
    pools: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    for dte in pools["expiry_dtes"]:
        calls = pools["strike_pools"].get(
            (dte, "call"),
            (),
        )
        puts = pools["strike_pools"].get(
            (dte, "put"),
            (),
        )

        calls_by_strike = {
            float(c["strike"]): c
            for c in calls
        }

        for short_put in puts:
            short_call = calls_by_strike.get(
                float(short_put["strike"])
            )

            if short_call is None:
                continue

            put_wings = _nearest_partners(
                short_put,
                puts,
                predicate=lambda c: c["strike"] < short_put["strike"],
            )
            call_wings = _nearest_partners(
                short_call,
                calls,
                predicate=lambda c: c["strike"] > short_call["strike"],
            )

            for long_put, long_call in zip(
                put_wings,
                call_wings,
            ):
                yield _emit_candidate(
                    operator_id,
                    [
                        _with_side(long_put, "long"),
                        _with_side(short_put, "short"),
                        _with_side(short_call, "short"),
                        _with_side(long_call, "long"),
                    ],
                    search_context={"dte": dte},
                )


def _iron_condor_iter(
    operator_id: str,
    pools: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    for dte in pools["expiry_dtes"]:
        calls = pools["strike_pools"].get(
            (dte, "call"),
            (),
        )
        puts = pools["strike_pools"].get(
            (dte, "put"),
            (),
        )

        for short_put in puts:
            short_calls = _nearest_partners(
                short_put,
                calls,
                predicate=lambda c: c["strike"] > short_put["strike"],
            )
            put_wings = _nearest_partners(
                short_put,
                puts,
                predicate=lambda c: c["strike"] < short_put["strike"],
            )

            for rank, short_call in enumerate(short_calls):
                call_wings = _nearest_partners(
                    short_call,
                    calls,
                    predicate=lambda c: c["strike"] > short_call["strike"],
                )

                if not put_wings or not call_wings:
                    continue

                long_put = put_wings[
                    min(rank, len(put_wings) - 1)
                ]
                long_call = call_wings[
                    min(rank, len(call_wings) - 1)
                ]

                yield _emit_candidate(
                    operator_id,
                    [
                        _with_side(long_put, "long"),
                        _with_side(short_put, "short"),
                        _with_side(short_call, "short"),
                        _with_side(long_call, "long"),
                    ],
                    search_context={"dte": dte},
                )


def operator_iterator(
    operator_id: str,
    pools: Mapping[str, Any],
) -> Iterator[dict[str, Any]]:
    if operator_id == "long_call":
        return _single_leg_iter(
            operator_id,
            pools,
            "call",
        )
    if operator_id == "long_put":
        return _single_leg_iter(
            operator_id,
            pools,
            "put",
        )
    if operator_id in {
        "bear_call_credit_spread",
        "bear_put_debit_spread",
        "bull_call_debit_spread",
        "bull_put_credit_spread",
    }:
        return _vertical_iter(
            operator_id,
            pools,
        )
    if operator_id in {
        "call_calendar",
        "put_calendar",
    }:
        return _calendar_iter(
            operator_id,
            pools,
        )
    if operator_id in {
        "call_diagonal",
        "put_diagonal",
    }:
        return _diagonal_iter(
            operator_id,
            pools,
        )
    if operator_id == "long_straddle":
        return _straddle_iter(
            operator_id,
            pools,
        )
    if operator_id == "long_strangle":
        return _strangle_iter(
            operator_id,
            pools,
        )
    if operator_id in {
        "long_call_butterfly",
        "long_put_butterfly",
    }:
        return _butterfly_iter(
            operator_id,
            pools,
        )
    if operator_id == "iron_butterfly":
        return _iron_butterfly_iter(
            operator_id,
            pools,
        )
    if operator_id == "iron_condor":
        return _iron_condor_iter(
            operator_id,
            pools,
        )

    raise KeyError(
        f"no generator implementation for operator: {operator_id}"
    )


def validate_candidate_grammar(
    candidate: Mapping[str, Any],
) -> tuple[str, ...]:
    blockers: list[str] = []
    operator_id = str(candidate.get("operator_id") or "")
    record = operator_record(operator_id)
    legs = list(candidate.get("legs") or [])

    if len(legs) != int(record["leg_count"]):
        blockers.append("leg_count_mismatch")
        return tuple(blockers)

    dtes = [int(leg["dte"]) for leg in legs]
    strikes = [float(leg["strike"]) for leg in legs]
    rights = [str(leg["right"]) for leg in legs]

    if record["time_semantics"] == "SINGLE_EXPIRY":
        if len(set(dtes)) != 1:
            blockers.append("single_expiry_operator_has_multiple_dtes")
    else:
        if not min(dtes) < max(dtes):
            blockers.append("multi_time_operator_not_front_lt_back")

    if operator_id == "bull_call_debit_spread":
        if not (
            rights == ["call", "call"]
            and legs[0]["side"] == "long"
            and legs[1]["side"] == "short"
            and strikes[0] < strikes[1]
        ):
            blockers.append("bull_call_debit_grammar")
    elif operator_id == "bear_call_credit_spread":
        if not (
            rights == ["call", "call"]
            and legs[0]["side"] == "short"
            and legs[1]["side"] == "long"
            and strikes[0] < strikes[1]
        ):
            blockers.append("bear_call_credit_grammar")
    elif operator_id == "bear_put_debit_spread":
        if not (
            rights == ["put", "put"]
            and legs[0]["side"] == "short"
            and legs[1]["side"] == "long"
            and strikes[0] < strikes[1]
        ):
            blockers.append("bear_put_debit_grammar")
    elif operator_id == "bull_put_credit_spread":
        if not (
            rights == ["put", "put"]
            and legs[0]["side"] == "long"
            and legs[1]["side"] == "short"
            and strikes[0] < strikes[1]
        ):
            blockers.append("bull_put_credit_grammar")
    elif operator_id in {"call_calendar", "put_calendar"}:
        if not (
            dtes[0] < dtes[1]
            and strikes[0] == strikes[1]
            and legs[0]["side"] == "short"
            and legs[1]["side"] == "long"
        ):
            blockers.append("calendar_grammar")
    elif operator_id in {"call_diagonal", "put_diagonal"}:
        if not (
            dtes[0] < dtes[1]
            and strikes[0] != strikes[1]
            and legs[0]["side"] == "short"
            and legs[1]["side"] == "long"
        ):
            blockers.append("diagonal_grammar")
    elif operator_id == "long_straddle":
        if not (
            set(rights) == {"put", "call"}
            and strikes[0] == strikes[1]
            and all(leg["side"] == "long" for leg in legs)
        ):
            blockers.append("long_straddle_grammar")
    elif operator_id == "long_strangle":
        put_strikes = [
            float(leg["strike"])
            for leg in legs
            if leg["right"] == "put"
        ]
        call_strikes = [
            float(leg["strike"])
            for leg in legs
            if leg["right"] == "call"
        ]
        if not (
            len(put_strikes) == 1
            and len(call_strikes) == 1
            and put_strikes[0] < call_strikes[0]
            and all(leg["side"] == "long" for leg in legs)
        ):
            blockers.append("long_strangle_grammar")
    elif operator_id in {
        "long_call_butterfly",
        "long_put_butterfly",
    }:
        if not (
            strikes[0] < strikes[1] < strikes[2]
            and legs[0]["side"] == "long"
            and legs[1]["side"] == "short"
            and int(legs[1]["quantity"]) == 2
            and legs[2]["side"] == "long"
        ):
            blockers.append("long_butterfly_grammar")
    elif operator_id == "iron_butterfly":
        if not (
            rights == ["put", "put", "call", "call"]
            and strikes[0] < strikes[1]
            and strikes[1] == strikes[2]
            and strikes[2] < strikes[3]
        ):
            blockers.append("iron_butterfly_grammar")
    elif operator_id == "iron_condor":
        if not (
            rights == ["put", "put", "call", "call"]
            and strikes[0] < strikes[1] < strikes[2] < strikes[3]
        ):
            blockers.append("iron_condor_grammar")

    if candidate.get("economic_score") is not None:
        blockers.append("economic_score_should_be_none_prevaluation")

    if candidate.get("historical_expectancy_score") is not None:
        blockers.append("historical_expectancy_should_be_none")

    return tuple(blockers)


# v1.0.445mfi: pre-budget frozen-grammar parity guard for long butterflies
def _signalforge_is_asymmetric_long_butterfly_v1445mfi(candidate):
    def _leaf(obj, names):
        wanted = {str(x).lower() for x in names}
        if isinstance(obj, dict):
            for key, value in obj.items():
                if str(key).lower() in wanted and value is not None:
                    return value
            for value in obj.values():
                found = _leaf(value, names)
                if found is not None:
                    return found
        elif isinstance(obj, list):
            for value in obj:
                found = _leaf(value, names)
                if found is not None:
                    return found
        return None

    operator_value = _leaf(
        candidate,
        (
            "operator_id",
            "operator",
            "strategy_id",
            "strategy_name",
            "strategy",
            "family",
            "strategy_family",
        ),
    )
    operator_id = str(operator_value) if operator_value is not None else ""
    if operator_id not in ("long_call_butterfly", "long_put_butterfly"):
        return False

    def _legs(obj):
        if isinstance(obj, dict):
            for key, value in obj.items():
                if (
                    str(key).lower() in ("legs", "option_legs", "structure_legs", "candidate_legs")
                    and isinstance(value, list)
                    and all(isinstance(x, dict) for x in value)
                ):
                    return value
            for value in obj.values():
                found = _legs(value)
                if found is not None:
                    return found
        elif isinstance(obj, list):
            for value in obj:
                found = _legs(value)
                if found is not None:
                    return found
        return None

    legs = _legs(candidate)
    if not legs:
        return False

    strikes = []
    for leg in legs:
        raw = leg.get("strike")
        if raw is None:
            raw = leg.get("strike_price")
        if raw is None:
            continue
        try:
            strike = float(raw)
        except Exception:
            continue
        if strike == strike and strike not in (float("inf"), float("-inf")):
            strikes.append(strike)

    unique = sorted(set(strikes))
    if len(unique) != 3:
        return False

    left = unique[1] - unique[0]
    right = unique[2] - unique[1]
    tolerance = 1e-9 * max(1.0, abs(left), abs(right))
    return abs(left - right) > tolerance

def generate_bounded_candidates(
    *,
    request_id: str,
    symbol: str,
    decision_date: str,
    raw_contracts: Sequence[Mapping[str, Any]],
    forecast_bundle: Sequence[Mapping[str, Any]],
    opportunity_context: Mapping[str, Any] | None = None,
    budget: GenerationBudget | None = None,
    opportunity_scheduling_context: OpportunitySchedulingContext | None = None,
) -> Iterator[dict[str, Any]]:
    if budget is None:
        budget = GenerationBudget()

    pools = build_bounded_contract_pools(
        raw_contracts,
        symbol=symbol,
        decision_date=decision_date,
        forecast_bundle=forecast_bundle,
    )

    active = deque()
    counts = Counter()

    accepted_operator_ids = tuple(operator_ids())
    scheduled_operator_ids = operator_schedule_order(
        accepted_operator_ids,
        opportunity_context,
    )

    if (
        len(scheduled_operator_ids) != len(accepted_operator_ids)
        or set(scheduled_operator_ids) != set(accepted_operator_ids)
    ):
        raise ValueError(
            "Opportunity scheduler changed accepted operator membership"
        )

    if opportunity_scheduling_context is not None:
        scheduled_operator_ids = schedule_operator_ids(
            scheduled_operator_ids,
            opportunity_scheduling_context,
        )
    for operator_id in scheduled_operator_ids:
        active.append(
            (
                operator_id,
                operator_iterator(
                    operator_id,
                    pools,
                ),
            )
        )

    emitted = 0
    seen_candidate_keys: set[str] = set()

    while active and emitted < MAX_CANDIDATES_PER_REQUEST:
        operator_id, iterator = active.popleft()

        if counts[operator_id] >= MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST:
            continue

        try:
            candidate = next(iterator)
        except StopIteration:
            continue

        if candidate["candidate_key"] in seen_candidate_keys:
            active.append((operator_id, iterator))
            continue

        grammar_blockers = validate_candidate_grammar(
            candidate
        )

        if grammar_blockers:
            raise ValueError(
                f"candidate grammar violation for {operator_id}: "
                + "; ".join(grammar_blockers)
            )

        if _signalforge_is_asymmetric_long_butterfly_v1445mfi(candidate):
            continue

        if not budget.consume():
            break

        candidate["request_id"] = request_id
        candidate["symbol"] = symbol.upper()
        candidate["decision_date"] = decision_date
        candidate["search_sequence"] = emitted
        candidate["operator_sequence"] = counts[operator_id]

        yield candidate

        seen_candidate_keys.add(
            candidate["candidate_key"]
        )
        counts[operator_id] += 1
        emitted += 1

        if counts[operator_id] < MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST:
            active.append((operator_id, iterator))


def validate_core_contract() -> tuple[str, ...]:
    blockers: list[str] = []

    if tuple(operator_ids()) != EXPECTED_OPERATOR_IDS:
        blockers.append("operator_registry_mismatch")

    if MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST != 64:
        blockers.append("operator_cap_not_64")

    if MAX_CANDIDATES_PER_REQUEST != 512:
        blockers.append("request_cap_not_512")

    if MAX_CANDIDATES_GLOBAL != 98816:
        blockers.append("global_cap_not_98816")

    if MAX_UNIQUE_EXPIRIES_PER_REQUEST != 10:
        blockers.append("expiry_cap_not_10")

    if MAX_STRIKES_PER_RIGHT_PER_EXPIRY != 24:
        blockers.append("strike_cap_not_24")

    if MAX_PARTNER_STRIKES_PER_ANCHOR != 4:
        blockers.append("partner_cap_not_4")

    return tuple(blockers)
