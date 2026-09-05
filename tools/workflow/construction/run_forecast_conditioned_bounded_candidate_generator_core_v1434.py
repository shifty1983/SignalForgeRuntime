from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any

VERSION = "1.0.434"

V1433_REL = Path(
    "artifacts/current_run/"
    "06_construction_native_topology_registry_workflow_closure_v1433/"
    "construction_native_topology_registry_workflow_closure_result_v1433.json"
)
V1426_POLICY_REL = Path(
    "artifacts/current_run/"
    "06_prespecified_hard_search_cap_policy_v1426/"
    "prespecified_forecast_conditioned_hard_search_cap_policy_v1426.json"
)
CORE_REGISTRY_REL = Path(
    "src/signalforge/engines/construction/search_topology_registry.py"
)
CORE_GENERATOR_REL = Path(
    "src/signalforge/engines/construction/bounded_candidate_generator.py"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "06_forecast_conditioned_bounded_candidate_generator_core_v1434"
)

EXPECTED_OPERATORS = (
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

CORE_SOURCE_TEMPLATE = '"""Forecast-conditioned bounded candidate generator.\n\nProspective SignalForge Construction/Search core.\n\nThis module:\n- consumes normalized option contracts plus the five-horizon Forecast bundle,\n- builds bounded expiry and strike pools,\n- generates candidates lazily through Construction-native topology operators,\n- enforces hard search budgets before/while generation,\n- does not use Strategy Family Eligibility or historical expectancy.\n\nIt does NOT perform final economic ranking, fill modeling, portfolio selection,\nor historical replay.\n"""\n\nfrom __future__ import annotations\n\nimport hashlib\nimport json\nimport math\nfrom collections import Counter, deque\nfrom dataclasses import dataclass\nfrom datetime import date\nfrom typing import Any, Iterator, Mapping, Sequence\n\nfrom .search_topology_registry import (\n    MAX_CANDIDATES_GLOBAL,\n    MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST,\n    MAX_CANDIDATES_PER_REQUEST,\n    operator_ids,\n    operator_record,\n)\n\nGENERATOR_VERSION = "1.0.434"\nTOPOLOGY_REGISTRY_SHA256 = "__REGISTRY_SHA__"\nHARD_CAP_POLICY_SHA256 = "__POLICY_SHA__"\n\nFORECAST_HORIZONS = (5, 10, 20, 40, 60)\n\nMAX_EXPIRY_ANCHORS_PER_HORIZON = 2\nMAX_UNIQUE_EXPIRIES_PER_REQUEST = 10\nMAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST = 10\nMAX_STRIKES_PER_RIGHT_PER_EXPIRY = 24\nMAX_PARTNER_STRIKES_PER_ANCHOR = 4\n\nMOVE_UNIT_TARGETS = (-2.0, -1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0)\nABS_DELTA_TARGETS = (0.10, 0.20, 0.25, 0.30, 0.40, 0.50)\n\nEXPECTED_OPERATOR_IDS = (\n    "bear_call_credit_spread",\n    "bear_put_debit_spread",\n    "bull_call_debit_spread",\n    "bull_put_credit_spread",\n    "call_calendar",\n    "long_call",\n    "long_put",\n    "long_straddle",\n    "long_strangle",\n    "put_calendar",\n    "call_diagonal",\n    "iron_butterfly",\n    "iron_condor",\n    "long_call_butterfly",\n    "long_put_butterfly",\n    "put_diagonal",\n)\n\n\n@dataclass\nclass GenerationBudget:\n    global_remaining: int = MAX_CANDIDATES_GLOBAL\n\n    def consume(self) -> bool:\n        if self.global_remaining <= 0:\n            return False\n        self.global_remaining -= 1\n        return True\n\n\ndef _first(row: Mapping[str, Any], names: Sequence[str]) -> Any:\n    for name in names:\n        if name in row:\n            value = row.get(name)\n            if value is not None and not (\n                isinstance(value, str) and not value.strip()\n            ):\n                return value\n    return None\n\n\ndef _float(value: Any) -> float | None:\n    if isinstance(value, bool) or value is None:\n        return None\n    try:\n        number = float(value)\n    except Exception:\n        return None\n    return number if math.isfinite(number) else None\n\n\ndef _iso_date(value: Any) -> str | None:\n    if value is None:\n        return None\n    text = str(value).strip()\n    if len(text) < 10:\n        return None\n    candidate = text[:10]\n    try:\n        return date.fromisoformat(candidate).isoformat()\n    except Exception:\n        return None\n\n\ndef _right(value: Any) -> str | None:\n    if value is None:\n        return None\n    text = str(value).strip().lower()\n    if text in {"c", "call", "calls"}:\n        return "call"\n    if text in {"p", "put", "puts"}:\n        return "put"\n    return None\n\n\ndef canonical_contract_id(\n    symbol: str,\n    expiration: str,\n    right: str,\n    strike: float,\n) -> str:\n    return f"{symbol}|{expiration}|{right}|{strike:.8f}"\n\n\ndef normalize_contract(\n    row: Mapping[str, Any],\n    *,\n    decision_date: str,\n    expected_symbol: str | None = None,\n) -> dict[str, Any]:\n    symbol = str(\n        _first(row, ("symbol", "underlying_symbol")) or ""\n    ).strip().upper()\n    expiration = _iso_date(\n        _first(row, ("expiration", "expiration_date"))\n    )\n    right = _right(\n        _first(row, ("right", "option_type"))\n    )\n    strike = _float(row.get("strike"))\n    spot = _float(\n        _first(\n            row,\n            (\n                "underlying_price",\n                "underlying_last",\n                "underlying_close",\n                "underlying_mark",\n                "underlying_mid",\n                "spot",\n                "spot_price",\n                "stock_price",\n            ),\n        )\n    )\n    delta = _float(row.get("delta"))\n\n    if not symbol:\n        raise ValueError("contract symbol missing")\n    if expected_symbol and symbol != expected_symbol.upper():\n        raise ValueError(\n            f"contract symbol mismatch: {symbol} != {expected_symbol.upper()}"\n        )\n    if expiration is None:\n        raise ValueError("contract expiration missing/invalid")\n    if right not in {"call", "put"}:\n        raise ValueError("contract right missing/invalid")\n    if strike is None or strike <= 0:\n        raise ValueError("contract strike missing/nonpositive")\n    if spot is None or spot <= 0:\n        raise ValueError("underlying spot missing/nonpositive")\n    if delta is None:\n        raise ValueError("delta missing/nonfinite")\n\n    decision = date.fromisoformat(decision_date)\n    expiry = date.fromisoformat(expiration)\n    dte = (expiry - decision).days\n\n    if dte < 0:\n        raise ValueError("expired contract")\n\n    return {\n        "contract_id": canonical_contract_id(\n            symbol,\n            expiration,\n            right,\n            strike,\n        ),\n        "symbol": symbol,\n        "decision_date": decision_date,\n        "expiration": expiration,\n        "dte": dte,\n        "right": right,\n        "strike": strike,\n        "underlying_price": spot,\n        "delta": delta,\n        "raw": dict(row),\n    }\n\n\ndef _leaf_values(obj: Any, leaf_name: str) -> list[Any]:\n    out: list[Any] = []\n\n    if isinstance(obj, Mapping):\n        for key, value in obj.items():\n            if str(key).lower() == leaf_name.lower():\n                out.append(value)\n            if isinstance(value, Mapping):\n                out.extend(\n                    _leaf_values(value, leaf_name)\n                )\n    return out\n\n\ndef _numeric_leaf(\n    obj: Mapping[str, Any],\n    leaf_name: str,\n) -> float | None:\n    for value in _leaf_values(obj, leaf_name):\n        number = _float(value)\n        if number is not None:\n            return number\n    return None\n\n\ndef normalize_forecast_bundle(\n    rows: Sequence[Mapping[str, Any]],\n) -> dict[int, dict[str, float | None]]:\n    out: dict[int, dict[str, float | None]] = {}\n\n    for row in rows:\n        horizon_raw = (\n            row.get("horizon_days")\n            if "horizon_days" in row\n            else row.get("horizon")\n        )\n\n        try:\n            horizon = int(horizon_raw)\n        except Exception as exc:\n            raise ValueError(\n                f"invalid Forecast horizon: {horizon_raw}"\n            ) from exc\n\n        if horizon not in FORECAST_HORIZONS:\n            raise ValueError(\n                f"unexpected Forecast horizon: {horizon}"\n            )\n        if horizon in out:\n            raise ValueError(\n                f"duplicate Forecast horizon: {horizon}"\n            )\n\n        out[horizon] = {\n            "probability_up":\n                _numeric_leaf(row, "probability_up"),\n            "expected_return":\n                _numeric_leaf(row, "expected_return"),\n            "expected_absolute_move":\n                _numeric_leaf(row, "expected_absolute_move"),\n            "upside_tail":\n                _numeric_leaf(row, "upside_tail"),\n            "downside_tail":\n                _numeric_leaf(row, "downside_tail"),\n            "drawdown_before_upside":\n                _numeric_leaf(row, "drawdown_before_upside"),\n        }\n\n    if tuple(sorted(out)) != FORECAST_HORIZONS:\n        raise ValueError(\n            f"Forecast bundle horizons mismatch: {sorted(out)}"\n        )\n\n    if any(\n        out[h]["expected_absolute_move"] is None\n        for h in FORECAST_HORIZONS\n    ):\n        raise ValueError(\n            "expected_absolute_move missing from Forecast bundle"\n        )\n\n    return out\n\n\ndef select_expiry_anchors(\n    contracts: Sequence[Mapping[str, Any]],\n) -> tuple[int, ...]:\n    dtes = sorted({\n        int(contract["dte"])\n        for contract in contracts\n    })\n\n    if not dtes:\n        return ()\n\n    selected: list[int] = []\n\n    for horizon in FORECAST_HORIZONS:\n        earlier = [\n            dte\n            for dte in dtes\n            if dte <= horizon\n        ]\n        later = [\n            dte\n            for dte in dtes\n            if dte >= horizon\n        ]\n\n        if earlier:\n            selected.append(max(earlier))\n        if later:\n            selected.append(min(later))\n\n    deduped: list[int] = []\n\n    for dte in selected:\n        if dte not in deduped:\n            deduped.append(dte)\n\n    return tuple(\n        deduped[:MAX_UNIQUE_EXPIRIES_PER_REQUEST]\n    )\n\n\ndef select_ordered_expiry_pairs(\n    expiry_dtes: Sequence[int],\n) -> tuple[tuple[int, int], ...]:\n    available = sorted(set(int(x) for x in expiry_dtes))\n    candidates = []\n\n    for i, front_h in enumerate(FORECAST_HORIZONS):\n        for back_h in FORECAST_HORIZONS[i + 1:]:\n            best = None\n\n            for front in available:\n                for back in available:\n                    if front >= back:\n                        continue\n\n                    score = (\n                        abs(front - front_h)\n                        + abs(back - back_h),\n                        abs(front - front_h),\n                        abs(back - back_h),\n                        front,\n                        back,\n                    )\n\n                    if best is None or score < best[0]:\n                        best = (score, (front, back))\n\n            if best is not None:\n                candidates.append(best)\n\n    candidates.sort(\n        key=lambda item: item[0]\n    )\n\n    out: list[tuple[int, int]] = []\n\n    for _, pair in candidates:\n        if pair not in out:\n            out.append(pair)\n        if len(out) >= MAX_ORDERED_EXPIRY_PAIRS_PER_REQUEST:\n            break\n\n    return tuple(out)\n\n\ndef _nearest_forecast_horizon(dte: int) -> int:\n    return min(\n        FORECAST_HORIZONS,\n        key=lambda h: (abs(h - dte), h),\n    )\n\n\ndef _contract_coordinate(\n    contract: Mapping[str, Any],\n    expected_move: float,\n) -> dict[str, float]:\n    spot = float(contract["underlying_price"])\n    strike = float(contract["strike"])\n    log_moneyness = math.log(strike / spot)\n\n    if expected_move > 0:\n        move_units = log_moneyness / expected_move\n    elif log_moneyness == 0:\n        move_units = 0.0\n    else:\n        move_units = math.copysign(\n            float("inf"),\n            log_moneyness,\n        )\n\n    return {\n        "log_moneyness": log_moneyness,\n        "move_units": move_units,\n        "abs_delta": abs(float(contract["delta"])),\n    }\n\n\ndef select_strike_pool(\n    contracts: Sequence[Mapping[str, Any]],\n    *,\n    dte: int,\n    right: str,\n    forecast: Mapping[int, Mapping[str, float | None]],\n) -> tuple[dict[str, Any], ...]:\n    eligible = [\n        dict(contract)\n        for contract in contracts\n        if int(contract["dte"]) == int(dte)\n        and str(contract["right"]) == right\n    ]\n\n    if not eligible:\n        return ()\n\n    horizon = _nearest_forecast_horizon(dte)\n    expected_move = float(\n        forecast[horizon]["expected_absolute_move"] or 0.0\n    )\n\n    enriched = []\n\n    for contract in eligible:\n        enriched.append({\n            **contract,\n            "search_coordinate":\n                _contract_coordinate(\n                    contract,\n                    expected_move,\n                ),\n            "forecast_anchor_horizon":\n                horizon,\n        })\n\n    anchor_lists: list[list[dict[str, Any]]] = []\n\n    anchor_lists.append(\n        sorted(\n            enriched,\n            key=lambda c: (\n                abs(c["search_coordinate"]["log_moneyness"]),\n                c["strike"],\n                c["contract_id"],\n            ),\n        )\n    )\n\n    for target in MOVE_UNIT_TARGETS:\n        anchor_lists.append(\n            sorted(\n                enriched,\n                key=lambda c, target=target: (\n                    abs(\n                        c["search_coordinate"]["move_units"]\n                        - target\n                    ),\n                    abs(\n                        c["search_coordinate"]["log_moneyness"]\n                    ),\n                    c["strike"],\n                    c["contract_id"],\n                ),\n            )\n        )\n\n    for target in ABS_DELTA_TARGETS:\n        anchor_lists.append(\n            sorted(\n                enriched,\n                key=lambda c, target=target: (\n                    abs(\n                        c["search_coordinate"]["abs_delta"]\n                        - target\n                    ),\n                    abs(\n                        c["search_coordinate"]["log_moneyness"]\n                    ),\n                    c["strike"],\n                    c["contract_id"],\n                ),\n            )\n        )\n\n    selected: list[dict[str, Any]] = []\n    seen: set[str] = set()\n    cursor = [0] * len(anchor_lists)\n\n    while len(selected) < MAX_STRIKES_PER_RIGHT_PER_EXPIRY:\n        progressed = False\n\n        for idx, ranking in enumerate(anchor_lists):\n            while cursor[idx] < len(ranking):\n                contract = ranking[cursor[idx]]\n                cursor[idx] += 1\n\n                if contract["contract_id"] in seen:\n                    continue\n\n                selected.append(contract)\n                seen.add(contract["contract_id"])\n                progressed = True\n                break\n\n            if len(selected) >= MAX_STRIKES_PER_RIGHT_PER_EXPIRY:\n                break\n\n        if not progressed:\n            break\n\n    return tuple(selected)\n\n\ndef build_bounded_contract_pools(\n    raw_contracts: Sequence[Mapping[str, Any]],\n    *,\n    symbol: str,\n    decision_date: str,\n    forecast_bundle: Sequence[Mapping[str, Any]],\n) -> dict[str, Any]:\n    contracts = tuple(\n        normalize_contract(\n            row,\n            decision_date=decision_date,\n            expected_symbol=symbol,\n        )\n        for row in raw_contracts\n    )\n\n    ids = [\n        contract["contract_id"]\n        for contract in contracts\n    ]\n\n    if len(ids) != len(set(ids)):\n        raise ValueError(\n            "duplicate canonical contract IDs in request universe"\n        )\n\n    forecast = normalize_forecast_bundle(\n        forecast_bundle\n    )\n\n    expiry_dtes = select_expiry_anchors(\n        contracts\n    )\n    expiry_pairs = select_ordered_expiry_pairs(\n        expiry_dtes\n    )\n\n    strike_pools = {}\n\n    for dte in expiry_dtes:\n        for right in ("call", "put"):\n            strike_pools[(dte, right)] = select_strike_pool(\n                contracts,\n                dte=dte,\n                right=right,\n                forecast=forecast,\n            )\n\n    return {\n        "symbol": symbol.upper(),\n        "decision_date": decision_date,\n        "forecast": forecast,\n        "expiry_dtes": expiry_dtes,\n        "ordered_expiry_pairs": expiry_pairs,\n        "strike_pools": strike_pools,\n        "raw_contract_count": len(contracts),\n        "bounded_contract_reference_count": sum(\n            len(pool)\n            for pool in strike_pools.values()\n        ),\n    }\n\n\ndef _candidate_key(\n    operator_id: str,\n    legs: Sequence[Mapping[str, Any]],\n) -> str:\n    payload = {\n        "operator_id": operator_id,\n        "legs": [\n            {\n                "contract_id": leg["contract_id"],\n                "side": leg["side"],\n                "quantity": leg.get("quantity", 1),\n            }\n            for leg in legs\n        ],\n    }\n\n    raw = json.dumps(\n        payload,\n        sort_keys=True,\n        separators=(",", ":"),\n    )\n\n    return hashlib.sha256(\n        raw.encode("utf-8")\n    ).hexdigest()\n\n\ndef _emit_candidate(\n    operator_id: str,\n    legs: Sequence[Mapping[str, Any]],\n    *,\n    search_context: Mapping[str, Any],\n) -> dict[str, Any]:\n    candidate_legs = [\n        {\n            "contract_id": leg["contract_id"],\n            "symbol": leg["symbol"],\n            "expiration": leg["expiration"],\n            "dte": leg["dte"],\n            "right": leg["right"],\n            "strike": leg["strike"],\n            "side": leg["side"],\n            "quantity": int(leg.get("quantity", 1)),\n        }\n        for leg in legs\n    ]\n\n    return {\n        "candidate_key":\n            _candidate_key(operator_id, candidate_legs),\n        "operator_id":\n            operator_id,\n        "legs":\n            candidate_legs,\n        "search_context":\n            dict(search_context),\n        "economic_score":\n            None,\n        "execution_adjusted_score":\n            None,\n        "historical_expectancy_score":\n            None,\n    }\n\n\ndef _with_side(\n    contract: Mapping[str, Any],\n    side: str,\n    quantity: int = 1,\n) -> dict[str, Any]:\n    return {\n        **dict(contract),\n        "side": side,\n        "quantity": quantity,\n    }\n\n\ndef _nearest_partners(\n    anchor: Mapping[str, Any],\n    candidates: Sequence[Mapping[str, Any]],\n    *,\n    predicate,\n) -> tuple[dict[str, Any], ...]:\n    eligible = [\n        dict(candidate)\n        for candidate in candidates\n        if candidate["contract_id"] != anchor["contract_id"]\n        and predicate(candidate)\n    ]\n\n    eligible.sort(\n        key=lambda c: (\n            abs(float(c["strike"]) - float(anchor["strike"])),\n            abs(\n                c["search_coordinate"]["log_moneyness"]\n                - anchor["search_coordinate"]["log_moneyness"]\n            ),\n            c["strike"],\n            c["contract_id"],\n        )\n    )\n\n    return tuple(\n        eligible[:MAX_PARTNER_STRIKES_PER_ANCHOR]\n    )\n\n\ndef _single_leg_iter(\n    operator_id: str,\n    pools: Mapping[str, Any],\n    right: str,\n) -> Iterator[dict[str, Any]]:\n    for dte in pools["expiry_dtes"]:\n        for contract in pools["strike_pools"].get(\n            (dte, right),\n            (),\n        ):\n            yield _emit_candidate(\n                operator_id,\n                [_with_side(contract, "long")],\n                search_context={"dte": dte},\n            )\n\n\ndef _vertical_iter(\n    operator_id: str,\n    pools: Mapping[str, Any],\n) -> Iterator[dict[str, Any]]:\n    record = operator_record(operator_id)\n    right = record["rights"][0]\n    relation = record["strike_relation"]\n\n    for dte in pools["expiry_dtes"]:\n        strike_pool = pools["strike_pools"].get(\n            (dte, right),\n            (),\n        )\n\n        for lower in strike_pool:\n            uppers = _nearest_partners(\n                lower,\n                strike_pool,\n                predicate=lambda c: c["strike"] > lower["strike"],\n            )\n\n            for upper in uppers:\n                if relation == "LOWER_LONG_HIGHER_SHORT":\n                    legs = [\n                        _with_side(lower, "long"),\n                        _with_side(upper, "short"),\n                    ]\n                elif relation == "LOWER_SHORT_HIGHER_LONG":\n                    legs = [\n                        _with_side(lower, "short"),\n                        _with_side(upper, "long"),\n                    ]\n                else:\n                    raise ValueError(\n                        f"unsupported vertical relation: {relation}"\n                    )\n\n                yield _emit_candidate(\n                    operator_id,\n                    legs,\n                    search_context={"dte": dte},\n                )\n\n\ndef _calendar_iter(\n    operator_id: str,\n    pools: Mapping[str, Any],\n) -> Iterator[dict[str, Any]]:\n    right = operator_record(operator_id)["rights"][0]\n\n    for front_dte, back_dte in pools["ordered_expiry_pairs"]:\n        front = pools["strike_pools"].get(\n            (front_dte, right),\n            (),\n        )\n        back = pools["strike_pools"].get(\n            (back_dte, right),\n            (),\n        )\n\n        back_by_strike = {\n            float(contract["strike"]): contract\n            for contract in back\n        }\n\n        for front_contract in front:\n            back_contract = back_by_strike.get(\n                float(front_contract["strike"])\n            )\n\n            if back_contract is None:\n                continue\n\n            yield _emit_candidate(\n                operator_id,\n                [\n                    _with_side(front_contract, "short"),\n                    _with_side(back_contract, "long"),\n                ],\n                search_context={\n                    "front_dte": front_dte,\n                    "back_dte": back_dte,\n                },\n            )\n\n\ndef _diagonal_iter(\n    operator_id: str,\n    pools: Mapping[str, Any],\n) -> Iterator[dict[str, Any]]:\n    right = operator_record(operator_id)["rights"][0]\n\n    for front_dte, back_dte in pools["ordered_expiry_pairs"]:\n        front = pools["strike_pools"].get(\n            (front_dte, right),\n            (),\n        )\n        back = pools["strike_pools"].get(\n            (back_dte, right),\n            (),\n        )\n\n        for front_contract in front:\n            ranked = sorted(\n                back,\n                key=lambda c: (\n                    abs(\n                        float(c["strike"])\n                        - float(front_contract["strike"])\n                    ),\n                    c["strike"],\n                    c["contract_id"],\n                ),\n            )\n\n            for back_contract in ranked[\n                :MAX_PARTNER_STRIKES_PER_ANCHOR\n            ]:\n                yield _emit_candidate(\n                    operator_id,\n                    [\n                        _with_side(front_contract, "short"),\n                        _with_side(back_contract, "long"),\n                    ],\n                    search_context={\n                        "front_dte": front_dte,\n                        "back_dte": back_dte,\n                    },\n                )\n\n\ndef _straddle_iter(\n    operator_id: str,\n    pools: Mapping[str, Any],\n) -> Iterator[dict[str, Any]]:\n    for dte in pools["expiry_dtes"]:\n        calls = pools["strike_pools"].get(\n            (dte, "call"),\n            (),\n        )\n        puts = pools["strike_pools"].get(\n            (dte, "put"),\n            (),\n        )\n\n        call_by_strike = {\n            float(c["strike"]): c\n            for c in calls\n        }\n\n        for put in puts:\n            call = call_by_strike.get(\n                float(put["strike"])\n            )\n            if call is None:\n                continue\n\n            yield _emit_candidate(\n                operator_id,\n                [\n                    _with_side(put, "long"),\n                    _with_side(call, "long"),\n                ],\n                search_context={"dte": dte},\n            )\n\n\ndef _strangle_iter(\n    operator_id: str,\n    pools: Mapping[str, Any],\n) -> Iterator[dict[str, Any]]:\n    for dte in pools["expiry_dtes"]:\n        calls = pools["strike_pools"].get(\n            (dte, "call"),\n            (),\n        )\n        puts = pools["strike_pools"].get(\n            (dte, "put"),\n            (),\n        )\n\n        for put in puts:\n            calls_above = _nearest_partners(\n                put,\n                calls,\n                predicate=lambda c: c["strike"] > put["strike"],\n            )\n\n            for call in calls_above:\n                yield _emit_candidate(\n                    operator_id,\n                    [\n                        _with_side(put, "long"),\n                        _with_side(call, "long"),\n                    ],\n                    search_context={"dte": dte},\n                )\n\n\ndef _butterfly_iter(\n    operator_id: str,\n    pools: Mapping[str, Any],\n) -> Iterator[dict[str, Any]]:\n    right = operator_record(operator_id)["rights"][0]\n\n    for dte in pools["expiry_dtes"]:\n        strike_pool = pools["strike_pools"].get(\n            (dte, right),\n            (),\n        )\n\n        for center in strike_pool:\n            lowers = _nearest_partners(\n                center,\n                strike_pool,\n                predicate=lambda c: c["strike"] < center["strike"],\n            )\n            uppers = _nearest_partners(\n                center,\n                strike_pool,\n                predicate=lambda c: c["strike"] > center["strike"],\n            )\n\n            for lower, upper in zip(lowers, uppers):\n                yield _emit_candidate(\n                    operator_id,\n                    [\n                        _with_side(lower, "long"),\n                        _with_side(center, "short", 2),\n                        _with_side(upper, "long"),\n                    ],\n                    search_context={"dte": dte},\n                )\n\n\ndef _iron_butterfly_iter(\n    operator_id: str,\n    pools: Mapping[str, Any],\n) -> Iterator[dict[str, Any]]:\n    for dte in pools["expiry_dtes"]:\n        calls = pools["strike_pools"].get(\n            (dte, "call"),\n            (),\n        )\n        puts = pools["strike_pools"].get(\n            (dte, "put"),\n            (),\n        )\n\n        calls_by_strike = {\n            float(c["strike"]): c\n            for c in calls\n        }\n\n        for short_put in puts:\n            short_call = calls_by_strike.get(\n                float(short_put["strike"])\n            )\n\n            if short_call is None:\n                continue\n\n            put_wings = _nearest_partners(\n                short_put,\n                puts,\n                predicate=lambda c: c["strike"] < short_put["strike"],\n            )\n            call_wings = _nearest_partners(\n                short_call,\n                calls,\n                predicate=lambda c: c["strike"] > short_call["strike"],\n            )\n\n            for long_put, long_call in zip(\n                put_wings,\n                call_wings,\n            ):\n                yield _emit_candidate(\n                    operator_id,\n                    [\n                        _with_side(long_put, "long"),\n                        _with_side(short_put, "short"),\n                        _with_side(short_call, "short"),\n                        _with_side(long_call, "long"),\n                    ],\n                    search_context={"dte": dte},\n                )\n\n\ndef _iron_condor_iter(\n    operator_id: str,\n    pools: Mapping[str, Any],\n) -> Iterator[dict[str, Any]]:\n    for dte in pools["expiry_dtes"]:\n        calls = pools["strike_pools"].get(\n            (dte, "call"),\n            (),\n        )\n        puts = pools["strike_pools"].get(\n            (dte, "put"),\n            (),\n        )\n\n        for short_put in puts:\n            short_calls = _nearest_partners(\n                short_put,\n                calls,\n                predicate=lambda c: c["strike"] > short_put["strike"],\n            )\n            put_wings = _nearest_partners(\n                short_put,\n                puts,\n                predicate=lambda c: c["strike"] < short_put["strike"],\n            )\n\n            for rank, short_call in enumerate(short_calls):\n                call_wings = _nearest_partners(\n                    short_call,\n                    calls,\n                    predicate=lambda c: c["strike"] > short_call["strike"],\n                )\n\n                if not put_wings or not call_wings:\n                    continue\n\n                long_put = put_wings[\n                    min(rank, len(put_wings) - 1)\n                ]\n                long_call = call_wings[\n                    min(rank, len(call_wings) - 1)\n                ]\n\n                yield _emit_candidate(\n                    operator_id,\n                    [\n                        _with_side(long_put, "long"),\n                        _with_side(short_put, "short"),\n                        _with_side(short_call, "short"),\n                        _with_side(long_call, "long"),\n                    ],\n                    search_context={"dte": dte},\n                )\n\n\ndef operator_iterator(\n    operator_id: str,\n    pools: Mapping[str, Any],\n) -> Iterator[dict[str, Any]]:\n    if operator_id == "long_call":\n        return _single_leg_iter(\n            operator_id,\n            pools,\n            "call",\n        )\n    if operator_id == "long_put":\n        return _single_leg_iter(\n            operator_id,\n            pools,\n            "put",\n        )\n    if operator_id in {\n        "bear_call_credit_spread",\n        "bear_put_debit_spread",\n        "bull_call_debit_spread",\n        "bull_put_credit_spread",\n    }:\n        return _vertical_iter(\n            operator_id,\n            pools,\n        )\n    if operator_id in {\n        "call_calendar",\n        "put_calendar",\n    }:\n        return _calendar_iter(\n            operator_id,\n            pools,\n        )\n    if operator_id in {\n        "call_diagonal",\n        "put_diagonal",\n    }:\n        return _diagonal_iter(\n            operator_id,\n            pools,\n        )\n    if operator_id == "long_straddle":\n        return _straddle_iter(\n            operator_id,\n            pools,\n        )\n    if operator_id == "long_strangle":\n        return _strangle_iter(\n            operator_id,\n            pools,\n        )\n    if operator_id in {\n        "long_call_butterfly",\n        "long_put_butterfly",\n    }:\n        return _butterfly_iter(\n            operator_id,\n            pools,\n        )\n    if operator_id == "iron_butterfly":\n        return _iron_butterfly_iter(\n            operator_id,\n            pools,\n        )\n    if operator_id == "iron_condor":\n        return _iron_condor_iter(\n            operator_id,\n            pools,\n        )\n\n    raise KeyError(\n        f"no generator implementation for operator: {operator_id}"\n    )\n\n\ndef validate_candidate_grammar(\n    candidate: Mapping[str, Any],\n) -> tuple[str, ...]:\n    blockers: list[str] = []\n    operator_id = str(candidate.get("operator_id") or "")\n    record = operator_record(operator_id)\n    legs = list(candidate.get("legs") or [])\n\n    if len(legs) != int(record["leg_count"]):\n        blockers.append("leg_count_mismatch")\n        return tuple(blockers)\n\n    dtes = [int(leg["dte"]) for leg in legs]\n    strikes = [float(leg["strike"]) for leg in legs]\n    rights = [str(leg["right"]) for leg in legs]\n\n    if record["time_semantics"] == "SINGLE_EXPIRY":\n        if len(set(dtes)) != 1:\n            blockers.append("single_expiry_operator_has_multiple_dtes")\n    else:\n        if not min(dtes) < max(dtes):\n            blockers.append("multi_time_operator_not_front_lt_back")\n\n    if operator_id == "bull_call_debit_spread":\n        if not (\n            rights == ["call", "call"]\n            and legs[0]["side"] == "long"\n            and legs[1]["side"] == "short"\n            and strikes[0] < strikes[1]\n        ):\n            blockers.append("bull_call_debit_grammar")\n    elif operator_id == "bear_call_credit_spread":\n        if not (\n            rights == ["call", "call"]\n            and legs[0]["side"] == "short"\n            and legs[1]["side"] == "long"\n            and strikes[0] < strikes[1]\n        ):\n            blockers.append("bear_call_credit_grammar")\n    elif operator_id == "bear_put_debit_spread":\n        if not (\n            rights == ["put", "put"]\n            and legs[0]["side"] == "short"\n            and legs[1]["side"] == "long"\n            and strikes[0] < strikes[1]\n        ):\n            blockers.append("bear_put_debit_grammar")\n    elif operator_id == "bull_put_credit_spread":\n        if not (\n            rights == ["put", "put"]\n            and legs[0]["side"] == "long"\n            and legs[1]["side"] == "short"\n            and strikes[0] < strikes[1]\n        ):\n            blockers.append("bull_put_credit_grammar")\n    elif operator_id in {"call_calendar", "put_calendar"}:\n        if not (\n            dtes[0] < dtes[1]\n            and strikes[0] == strikes[1]\n            and legs[0]["side"] == "short"\n            and legs[1]["side"] == "long"\n        ):\n            blockers.append("calendar_grammar")\n    elif operator_id in {"call_diagonal", "put_diagonal"}:\n        if not (\n            dtes[0] < dtes[1]\n            and legs[0]["side"] == "short"\n            and legs[1]["side"] == "long"\n        ):\n            blockers.append("diagonal_grammar")\n    elif operator_id == "long_straddle":\n        if not (\n            set(rights) == {"put", "call"}\n            and strikes[0] == strikes[1]\n            and all(leg["side"] == "long" for leg in legs)\n        ):\n            blockers.append("long_straddle_grammar")\n    elif operator_id == "long_strangle":\n        put_strikes = [\n            float(leg["strike"])\n            for leg in legs\n            if leg["right"] == "put"\n        ]\n        call_strikes = [\n            float(leg["strike"])\n            for leg in legs\n            if leg["right"] == "call"\n        ]\n        if not (\n            len(put_strikes) == 1\n            and len(call_strikes) == 1\n            and put_strikes[0] < call_strikes[0]\n            and all(leg["side"] == "long" for leg in legs)\n        ):\n            blockers.append("long_strangle_grammar")\n    elif operator_id in {\n        "long_call_butterfly",\n        "long_put_butterfly",\n    }:\n        if not (\n            strikes[0] < strikes[1] < strikes[2]\n            and legs[0]["side"] == "long"\n            and legs[1]["side"] == "short"\n            and int(legs[1]["quantity"]) == 2\n            and legs[2]["side"] == "long"\n        ):\n            blockers.append("long_butterfly_grammar")\n    elif operator_id == "iron_butterfly":\n        if not (\n            rights == ["put", "put", "call", "call"]\n            and strikes[0] < strikes[1]\n            and strikes[1] == strikes[2]\n            and strikes[2] < strikes[3]\n        ):\n            blockers.append("iron_butterfly_grammar")\n    elif operator_id == "iron_condor":\n        if not (\n            rights == ["put", "put", "call", "call"]\n            and strikes[0] < strikes[1] < strikes[2] < strikes[3]\n        ):\n            blockers.append("iron_condor_grammar")\n\n    if candidate.get("economic_score") is not None:\n        blockers.append("economic_score_should_be_none_prevaluation")\n\n    if candidate.get("historical_expectancy_score") is not None:\n        blockers.append("historical_expectancy_should_be_none")\n\n    return tuple(blockers)\n\n\ndef generate_bounded_candidates(\n    *,\n    request_id: str,\n    symbol: str,\n    decision_date: str,\n    raw_contracts: Sequence[Mapping[str, Any]],\n    forecast_bundle: Sequence[Mapping[str, Any]],\n    budget: GenerationBudget | None = None,\n) -> Iterator[dict[str, Any]]:\n    if budget is None:\n        budget = GenerationBudget()\n\n    pools = build_bounded_contract_pools(\n        raw_contracts,\n        symbol=symbol,\n        decision_date=decision_date,\n        forecast_bundle=forecast_bundle,\n    )\n\n    active = deque()\n    counts = Counter()\n\n    for operator_id in operator_ids():\n        active.append(\n            (\n                operator_id,\n                operator_iterator(\n                    operator_id,\n                    pools,\n                ),\n            )\n        )\n\n    emitted = 0\n    seen_candidate_keys: set[str] = set()\n\n    while active and emitted < MAX_CANDIDATES_PER_REQUEST:\n        operator_id, iterator = active.popleft()\n\n        if counts[operator_id] >= MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST:\n            continue\n\n        try:\n            candidate = next(iterator)\n        except StopIteration:\n            continue\n\n        if candidate["candidate_key"] in seen_candidate_keys:\n            active.append((operator_id, iterator))\n            continue\n\n        grammar_blockers = validate_candidate_grammar(\n            candidate\n        )\n\n        if grammar_blockers:\n            raise ValueError(\n                f"candidate grammar violation for {operator_id}: "\n                + "; ".join(grammar_blockers)\n            )\n\n        if not budget.consume():\n            break\n\n        candidate["request_id"] = request_id\n        candidate["symbol"] = symbol.upper()\n        candidate["decision_date"] = decision_date\n        candidate["search_sequence"] = emitted\n        candidate["operator_sequence"] = counts[operator_id]\n\n        yield candidate\n\n        seen_candidate_keys.add(\n            candidate["candidate_key"]\n        )\n        counts[operator_id] += 1\n        emitted += 1\n\n        if counts[operator_id] < MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST:\n            active.append((operator_id, iterator))\n\n\ndef validate_core_contract() -> tuple[str, ...]:\n    blockers: list[str] = []\n\n    if tuple(operator_ids()) != EXPECTED_OPERATOR_IDS:\n        blockers.append("operator_registry_mismatch")\n\n    if MAX_CANDIDATES_PER_OPERATOR_PER_REQUEST != 64:\n        blockers.append("operator_cap_not_64")\n\n    if MAX_CANDIDATES_PER_REQUEST != 512:\n        blockers.append("request_cap_not_512")\n\n    if MAX_CANDIDATES_GLOBAL != 98816:\n        blockers.append("global_cap_not_98816")\n\n    if MAX_UNIQUE_EXPIRIES_PER_REQUEST != 10:\n        blockers.append("expiry_cap_not_10")\n\n    if MAX_STRIKES_PER_RIGHT_PER_EXPIRY != 24:\n        blockers.append("strike_cap_not_24")\n\n    if MAX_PARTNER_STRIKES_PER_ANCHOR != 4:\n        blockers.append("partner_cap_not_4")\n\n    return tuple(blockers)\n'


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def import_module(repo: Path, module_name: str, expected_path: Path):
    src_root = repo / "src"
    src_text = str(src_root)

    if src_text not in sys.path:
        sys.path.insert(0, src_text)

    importlib.invalidate_caches()

    if module_name in sys.modules:
        del sys.modules[module_name]

    module = importlib.import_module(module_name)

    loaded = Path(
        getattr(module, "__file__", "")
    ).resolve()

    if loaded != expected_path.resolve():
        raise RuntimeError(
            f"module path mismatch for {module_name}: "
            f"{loaded} != {expected_path.resolve()}"
        )

    return module


def synthetic_fixture():
    decision_date = "2026-08-27"
    symbol = "SYNTH"
    spot = 100.0
    dtes = (4, 8, 22, 50, 70)
    strikes = tuple(float(x) for x in range(80, 122, 2))

    rows = []

    for dte in dtes:
        expiration = (
            date.fromisoformat(decision_date)
            + timedelta(days=dte)
        ).isoformat()

        for right in ("call", "put"):
            for strike in strikes:
                m = (strike - spot) / spot

                if right == "call":
                    delta = max(
                        0.05,
                        min(0.95, 0.50 - 2.2 * m),
                    )
                else:
                    delta = -max(
                        0.05,
                        min(0.95, 0.50 + 2.2 * m),
                    )

                rows.append({
                    "symbol": symbol,
                    "decision_date": decision_date,
                    "expiration": expiration,
                    "right": right,
                    "strike": strike,
                    "underlying_price": spot,
                    "delta": delta,
                })

    forecast = []

    for horizon, move, probability, expected_return in (
        (5, 0.020, 0.52, 0.002),
        (10, 0.030, 0.53, 0.004),
        (20, 0.045, 0.55, 0.007),
        (40, 0.070, 0.56, 0.010),
        (60, 0.090, 0.57, 0.013),
    ):
        forecast.append({
            "symbol": symbol,
            "decision_date": decision_date,
            "horizon_days": horizon,
            "probability_up": probability,
            "expected_return": expected_return,
            "expected_absolute_move": move,
            "upside_tail": move * 1.8,
            "downside_tail": -move * 1.7,
            "drawdown_before_upside": -move * 0.8,
        })

    return decision_date, symbol, rows, forecast


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1433_path = repo / V1433_REL
    policy_path = repo / V1426_POLICY_REL
    registry_path = repo / CORE_REGISTRY_REL
    generator_path = repo / CORE_GENERATOR_REL

    for label, path in (
        ("v1433 topology workflow closure", v1433_path),
        ("v1426 hard-cap policy", policy_path),
        ("topology core registry", registry_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1433 = read_json(v1433_path)
    policy = read_json(policy_path)

    blockers = []

    if v1433.get("is_ready") is not True:
        blockers.append("v1433_not_ready")
    if v1433.get("decision") != (
        "CONSTRUCTION_NATIVE_TOPOLOGY_OPERATOR_REGISTRY_DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1433_decision_mismatch")
    if v1433.get("topology_operator_registry_status") != "COMPLETE_ACCEPTED":
        blockers.append("v1433_topology_not_complete_accepted")
    if v1433.get("construction_search_rebuild_overall_status") != "ACTIVE_UPDATE":
        blockers.append("v1433_rebuild_not_active_update")
    if v1433.get("candidate_generation_authorized") is not False:
        blockers.append("v1433_candidate_generation_authorized")
    if v1433.get("bounded_candidate_generator_core_built") is not False:
        blockers.append("v1433_generator_already_built")

    hard_caps = policy.get("hard_caps") or {}

    expected_caps = {
        "max_expiry_anchors_per_horizon": 2,
        "max_unique_expiries_per_request": 10,
        "max_ordered_expiry_pairs_per_request": 10,
        "max_strikes_per_right_per_expiry": 24,
        "max_partner_strikes_per_anchor": 4,
        "max_candidates_per_operator_per_request": 64,
        "max_candidates_per_request": 512,
        "max_candidates_global": 98816,
    }

    for key, expected in expected_caps.items():
        if hard_caps.get(key) != expected:
            blockers.append(
                f"hard_cap_mismatch:{key}:{hard_caps.get(key)}!={expected}"
            )

    if blockers:
        raise RuntimeError(
            "v1434 preflight blocked: " + "; ".join(blockers)
        )

    registry_module = import_module(
        repo,
        "signalforge.engines.construction.search_topology_registry",
        registry_path,
    )

    registry_validation = tuple(
        registry_module.validate_registry()
    )

    if registry_validation:
        raise RuntimeError(
            "topology registry validation blocked: "
            + "; ".join(registry_validation)
        )

    if tuple(registry_module.operator_ids()) != EXPECTED_OPERATORS:
        raise RuntimeError(
            "topology registry operator IDs changed"
        )

    registry_sha = sha256_file(registry_path)
    policy_sha = sha256_file(policy_path)

    rendered = (
        CORE_SOURCE_TEMPLATE
        .replace("__REGISTRY_SHA__", registry_sha)
        .replace("__POLICY_SHA__", policy_sha)
    )

    compile(
        rendered,
        str(generator_path),
        "exec",
    )

    source_mutation = False
    preexisting_identical = False

    if generator_path.exists():
        existing = generator_path.read_text(
            encoding="utf-8-sig",
            errors="strict",
        )

        if existing == rendered:
            preexisting_identical = True
        else:
            raise RuntimeError(
                "bounded candidate generator already exists with different "
                f"content; refusing overwrite: {generator_path}"
            )
    else:
        generator_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        tmp = generator_path.with_suffix(
            generator_path.suffix + ".v1434.tmp"
        )
        tmp.write_text(
            rendered,
            encoding="utf-8",
            newline="\n",
        )
        os.replace(tmp, generator_path)
        source_mutation = True

    generator = import_module(
        repo,
        "signalforge.engines.construction.bounded_candidate_generator",
        generator_path,
    )

    core_blockers = tuple(
        generator.validate_core_contract()
    )

    if core_blockers:
        raise RuntimeError(
            "generated core contract validation failed: "
            + "; ".join(core_blockers)
        )

    decision_date, symbol, rows, forecast = synthetic_fixture()

    pools = generator.build_bounded_contract_pools(
        rows,
        symbol=symbol,
        decision_date=decision_date,
        forecast_bundle=forecast,
    )

    synthetic_budget = generator.GenerationBudget(
        global_remaining=98816
    )

    candidates = list(
        generator.generate_bounded_candidates(
            request_id="SYNTH|2026-08-27",
            symbol=symbol,
            decision_date=decision_date,
            raw_contracts=rows,
            forecast_bundle=forecast,
            budget=synthetic_budget,
        )
    )

    synthetic_blockers = []

    if not candidates:
        synthetic_blockers.append("synthetic_candidate_count_zero")

    if len(candidates) > 512:
        synthetic_blockers.append(
            f"synthetic_request_cap_exceeded:{len(candidates)}"
        )

    by_operator = Counter(
        candidate["operator_id"]
        for candidate in candidates
    )

    missing_operators = (
        set(EXPECTED_OPERATORS)
        - set(by_operator)
    )

    if missing_operators:
        synthetic_blockers.append(
            "synthetic_operator_coverage_incomplete:"
            + ",".join(sorted(missing_operators))
        )

    if any(
        count > 64
        for count in by_operator.values()
    ):
        synthetic_blockers.append(
            "synthetic_operator_cap_exceeded"
        )

    candidate_keys = [
        candidate["candidate_key"]
        for candidate in candidates
    ]

    duplicate_candidate_key_count = (
        len(candidate_keys)
        - len(set(candidate_keys))
    )

    if duplicate_candidate_key_count:
        synthetic_blockers.append(
            f"synthetic_duplicate_candidate_keys:"
            f"{duplicate_candidate_key_count}"
        )

    grammar_violation_count = 0

    for candidate in candidates:
        violations = tuple(
            generator.validate_candidate_grammar(
                candidate
            )
        )

        if violations:
            grammar_violation_count += 1

    if grammar_violation_count:
        synthetic_blockers.append(
            f"synthetic_grammar_violation_count:{grammar_violation_count}"
        )

    if len(pools["expiry_dtes"]) > 10:
        synthetic_blockers.append(
            "synthetic_expiry_cap_exceeded"
        )

    if len(pools["ordered_expiry_pairs"]) > 10:
        synthetic_blockers.append(
            "synthetic_expiry_pair_cap_exceeded"
        )

    max_pool_size = max(
        (
            len(value)
            for value in pools["strike_pools"].values()
        ),
        default=0,
    )

    if max_pool_size > 24:
        synthetic_blockers.append(
            f"synthetic_strike_pool_cap_exceeded:{max_pool_size}"
        )

    if any(
        candidate.get("economic_score") is not None
        for candidate in candidates
    ):
        synthetic_blockers.append(
            "synthetic_economic_score_present_prevaluation"
        )

    if any(
        candidate.get("historical_expectancy_score") is not None
        for candidate in candidates
    ):
        synthetic_blockers.append(
            "synthetic_historical_expectancy_present"
        )

    first_round = [
        candidate["operator_id"]
        for candidate in candidates[:len(EXPECTED_OPERATORS)]
    ]

    round_robin_proven = (
        len(first_round) == len(EXPECTED_OPERATORS)
        and set(first_round) == set(EXPECTED_OPERATORS)
        and len(first_round) == len(set(first_round))
    )

    if not round_robin_proven:
        synthetic_blockers.append(
            "synthetic_round_robin_first_round_coverage_failed"
        )

    ready = not synthetic_blockers

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    manifest = {
        "artifact_type":
            "signalforge_forecast_conditioned_bounded_candidate_generator_core",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "FORECAST_CONDITIONED_BOUNDED_CANDIDATE_GENERATOR_CORE_INSTALLED_SYNTHETICALLY_VALIDATED_ACCEPTED"
            if ready
            else "BOUNDED_CANDIDATE_GENERATOR_CORE_SYNTHETIC_VALIDATION_BLOCKED"
        ),
        "prospective_core": {
            "path": str(generator_path.resolve()),
            "sha256": sha256_file(generator_path),
            "module":
                "signalforge.engines.construction.bounded_candidate_generator",
            "source_mutation":
                source_mutation,
            "preexisting_identical":
                preexisting_identical,
        },
        "bound_authorities": {
            "topology_registry": {
                "path": str(registry_path.resolve()),
                "sha256": registry_sha,
                "operator_count": 16,
            },
            "hard_cap_policy": {
                "path": str(policy_path.resolve()),
                "sha256": policy_sha,
            },
        },
        "synthetic_validation": {
            "executed": True,
            "live_current_universe_used": False,
            "raw_contract_count": len(rows),
            "selected_expiry_dtes": list(pools["expiry_dtes"]),
            "ordered_expiry_pair_count":
                len(pools["ordered_expiry_pairs"]),
            "max_strike_pool_size": max_pool_size,
            "candidate_count": len(candidates),
            "operator_candidate_counts":
                dict(sorted(by_operator.items())),
            "operator_coverage_count": len(by_operator),
            "first_round_operator_ids": first_round,
            "round_robin_first_round_coverage_proven":
                round_robin_proven,
            "grammar_violation_count":
                grammar_violation_count,
            "duplicate_candidate_key_count":
                duplicate_candidate_key_count,
            "remaining_synthetic_global_budget":
                synthetic_budget.global_remaining,
        },
        "governance": {
            "forecast_role":
                "QUANTITATIVE_SEARCH_AUTHORITY",
            "opportunity_consumed_by_core":
                False,
            "opportunity_adapter_pending":
                True,
            "strategy_family_eligibility_authority":
                False,
            "old_stage04_strategy_mapping_used":
                False,
            "historical_expectancy_search_input":
                False,
            "historical_expectancy_primary_live_ranker":
                False,
            "full_cartesian_materialization":
                False,
            "generate_then_truncate":
                False,
            "lazy_generation":
                True,
            "final_economic_ranking_performed":
                False,
        },
        "integration_state": {
            "existing_v1546_validator_binding":
                False,
            "live_single_request_canary_executed":
                False,
            "live_193_request_generation_executed":
                False,
            "live_candidate_generation_authorized":
                False,
            "forecast_conditioned_valuation_started":
                False,
            "execution_fill_advance_authorized":
                False,
            "workflow_mutation":
                False,
        },
        "blocker_count":
            len(synthetic_blockers),
        "blockers":
            synthetic_blockers,
        "next_gate": (
            "DOCUMENT_BOUNDED_CANDIDATE_GENERATOR_CORE_COMPLETE_ACCEPTED"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1434_BLOCKERS"
        ),
    }

    manifest_path = (
        out_dir
        / "forecast_conditioned_bounded_candidate_generator_core_v1434.json"
    )
    write_json(
        manifest_path,
        manifest,
    )

    result = {
        "artifact_type":
            "signalforge_forecast_conditioned_bounded_candidate_generator_core_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision":
            manifest["decision"],
        "prospective_core_installed":
            True,
        "prospective_core_path":
            str(generator_path.resolve()),
        "prospective_core_sha256":
            sha256_file(generator_path),
        "source_mutation":
            source_mutation,
        "operator_count":
            16,
        "operator_implementation_count":
            16,
        "synthetic_self_test_executed":
            True,
        "synthetic_live_data_used":
            False,
        "synthetic_candidate_count":
            len(candidates),
        "synthetic_operator_coverage_count":
            len(by_operator),
        "synthetic_max_operator_candidate_count":
            max(by_operator.values())
            if by_operator
            else 0,
        "synthetic_max_strike_pool_size":
            max_pool_size,
        "synthetic_expiry_count":
            len(pools["expiry_dtes"]),
        "synthetic_expiry_pair_count":
            len(pools["ordered_expiry_pairs"]),
        "synthetic_grammar_violation_count":
            grammar_violation_count,
        "synthetic_duplicate_candidate_key_count":
            duplicate_candidate_key_count,
        "round_robin_first_round_coverage_proven":
            round_robin_proven,
        "strategy_family_eligibility_authority":
            False,
        "old_stage04_strategy_mapping_used":
            False,
        "historical_expectancy_search_input":
            False,
        "full_cartesian_materialization":
            False,
        "existing_v1546_validator_binding":
            False,
        "live_single_request_canary_executed":
            False,
        "live_193_request_generation_executed":
            False,
        "live_candidate_generation_authorized":
            False,
        "workflow_mutation":
            False,
        "manifest":
            str(manifest_path),
        "manifest_sha256":
            sha256_file(manifest_path),
        "blocker_count":
            len(synthetic_blockers),
        "blockers":
            synthetic_blockers,
        "next_gate":
            manifest["next_gate"],
    }

    result_path = (
        out_dir
        / "forecast_conditioned_bounded_candidate_generator_core_result_v1434.json"
    )
    write_json(
        result_path,
        result,
    )

    print(
        "--- Forecast-conditioned bounded candidate-generator core "
        "v1.0.434 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print("prospective_core_installed:       True")
    print(f"prospective_core_path:            {generator_path}")
    print(f"source_mutation:                  {source_mutation}")
    print("operator_count:                   16")
    print("operator_implementation_count:    16")
    print("synthetic_self_test_executed:     True")
    print("synthetic_live_data_used:         False")
    print(f"synthetic_raw_contract_count:     {len(rows)}")
    print(f"synthetic_expiry_dtes:            {list(pools['expiry_dtes'])}")
    print(
        f"synthetic_expiry_pair_count:      "
        f"{len(pools['ordered_expiry_pairs'])}"
    )
    print(
        f"synthetic_max_strike_pool_size:   "
        f"{max_pool_size}"
    )
    print(
        f"synthetic_candidate_count:        "
        f"{len(candidates)}"
    )
    print(
        f"synthetic_operator_coverage_count:"
        f"{len(by_operator)}"
    )
    print(
        f"synthetic_max_operator_candidate_count:"
        f"{max(by_operator.values()) if by_operator else 0}"
    )
    print(
        f"synthetic_grammar_violation_count:"
        f"{grammar_violation_count}"
    )
    print(
        "synthetic_duplicate_candidate_key_count:"
        f"{duplicate_candidate_key_count}"
    )
    print(
        "round_robin_first_round_coverage_proven:"
        f"{round_robin_proven}"
    )

    print()
    print("--- synthetic operator candidate counts ---")
    for operator_id in EXPECTED_OPERATORS:
        print(
            f"{operator_id}: "
            f"{by_operator.get(operator_id, 0)}"
        )

    print()
    print("--- governance ---")
    print("strategy_family_eligibility_authority:False")
    print("old_stage04_strategy_mapping_used:False")
    print("historical_expectancy_search_input:False")
    print("full_cartesian_materialization:    False")
    print("existing_v1546_validator_binding:  False")
    print("live_single_request_canary_executed:False")
    print("live_193_request_generation_executed:False")
    print("live_candidate_generation_authorized:False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(synthetic_blockers)}")

    for blocker in synthetic_blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"manifest:                          {manifest_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
