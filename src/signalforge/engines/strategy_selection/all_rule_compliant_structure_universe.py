from __future__ import annotations

import bisect
import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Iterable


SCHEMA_VERSION = "signalforge_all_rule_compliant_structure_universe.v1"
SUPPORTED_STRATEGIES = (
    "long_call",
    "long_put",
    "bull_call_debit_spread",
    "bear_put_debit_spread",
    "put_credit_spread",
    "call_credit_spread",
    "iron_condor",
    "iron_butterfly",
    "calendar_spread",
    "diagonal_spread",
)


@dataclass(frozen=True)
class CandidateStructureSummary:
    structure_count: int
    leg_row_count: int
    expiration_count_with_structures: int
    sample_structures: tuple[dict[str, Any], ...]
    enumeration_state: str
    block_reasons: tuple[str, ...]


def _number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result):
        return None
    return result


def _integer(value: Any) -> int | None:
    number = _number(value)
    return None if number is None else int(number)


def _date(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value)
    return text[:10] if len(text) >= 10 else None


def candidate_strategy(candidate: Mapping[str, Any]) -> str:
    return str(
        candidate.get("strategy")
        or candidate.get("candidate_strategy")
        or candidate.get("selected_strategy")
        or ""
    ).strip().lower()


def candidate_id(candidate: Mapping[str, Any]) -> str:
    explicit = (
        candidate.get("strategy_candidate_id")
        or candidate.get("candidate_row_id")
        or candidate.get("source_strategy_candidate_id")
    )
    if explicit not in (None, ""):
        return str(explicit)
    symbol = str(candidate.get("symbol") or candidate.get("underlying_symbol") or "")
    decision_date = _date(candidate.get("decision_date") or candidate.get("date")) or ""
    strategy = candidate_strategy(candidate)
    horizon = _integer(candidate.get("holding_period_days"))
    instance = candidate.get("strategy_instance") or candidate.get("candidate_rank") or ""
    return f"{symbol}|{decision_date}|{strategy}|{horizon}|{instance}"


def lifecycle_policy_for_strategy(strategy: str) -> str:
    if strategy == "calendar_spread":
        return "calendar_close_before_front_expiry.planning_25pct_fees.contract_only.v1"
    if strategy == "diagonal_spread":
        return "diagonal_close_before_front_expiry.planning_25pct_fees.contract_only.v1"
    return "scheduled_close_common_date.planning_25pct_fees.v1"


def structure_signature(legs: Iterable[Mapping[str, Any]]) -> str:
    values = []
    for leg in legs:
        values.append(
            (
                str(leg.get("role") or ""),
                str(leg.get("action") or "").lower(),
                int(_integer(leg.get("quantity")) or 1),
                str(leg.get("option_symbol") or ""),
                str(leg.get("option_right") or leg.get("right") or "").lower(),
                _date(leg.get("expiration")) or "",
                _number(leg.get("strike")),
            )
        )
    return json.dumps(values, separators=(",", ":"), ensure_ascii=True)


def structure_id(source_candidate_id: str, lifecycle_policy_id: str, legs: Iterable[Mapping[str, Any]]) -> str:
    payload = f"{source_candidate_id}|{lifecycle_policy_id}|{structure_signature(legs)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _entry_rules(strategy_map: Mapping[str, Any], strategy: str, alignment_module: Any) -> Mapping[str, Any] | None:
    rule = alignment_module.find_strategy_execution_rule(strategy_map, strategy=strategy)
    if not isinstance(rule, Mapping):
        return None
    entry = rule.get("entry") or rule.get("entry_rules")
    return entry if isinstance(entry, Mapping) else None


def _bounds(entry: Mapping[str, Any], *, side: str, right: str) -> tuple[float | None, float | None]:
    if side == "long":
        return _number(entry.get("long_leg_delta_min")), _number(entry.get("long_leg_delta_max"))
    specific_min = _number(entry.get(f"short_{right}_delta_min"))
    specific_max = _number(entry.get(f"short_{right}_delta_max"))
    if specific_min is not None or specific_max is not None:
        return specific_min, specific_max
    return _number(entry.get("short_leg_delta_min")), _number(entry.get("short_leg_delta_max"))


def _option_allowed(
    option: Mapping[str, Any],
    *,
    right: str,
    side: str,
    entry: Mapping[str, Any],
    max_spread_pct: float,
    leg_selection_module: Any,
) -> bool:
    if not leg_selection_module._valid_option(option, max_spread_pct=max_spread_pct):
        return False
    if leg_selection_module._right(option) != right:
        return False
    dte = leg_selection_module._dte(option)
    dte_min = _number(entry.get("dte_min"))
    dte_max = _number(entry.get("dte_max"))
    if dte is None:
        return False
    if dte_min is not None and dte < dte_min:
        return False
    if dte_max is not None and dte > dte_max:
        return False
    low, high = _bounds(entry, side=side, right=right)
    delta = leg_selection_module._delta_abs(option)
    if low is not None or high is not None:
        if delta is None:
            return False
        if low is not None and delta < low:
            return False
        if high is not None and delta > high:
            return False
    return True


def _eligible_groups(
    options: list[Mapping[str, Any]],
    *,
    holding_period_days: int,
    exit_buffer_days: int,
    entry: Mapping[str, Any],
    leg_selection_module: Any,
) -> list[tuple[str, int, list[Mapping[str, Any]]]]:
    required = holding_period_days + exit_buffer_days
    dte_min = _number(entry.get("dte_min"))
    dte_max = _number(entry.get("dte_max"))
    minimum = max(float(required), dte_min if dte_min is not None else float(required))
    result: list[tuple[str, int, list[Mapping[str, Any]]]] = []
    for expiration, group in leg_selection_module._group_by_expiration(options).items():
        dte = leg_selection_module._expiration_dte(group)
        if dte is None or dte < minimum:
            continue
        if dte_max is not None and dte > dte_max:
            continue
        result.append((expiration, dte, list(group)))
    result.sort(key=lambda item: (abs(item[1] - required), item[0]))
    return result


def _leg(option: Mapping[str, Any], *, action: str, role: str, leg_selection_module: Any) -> dict[str, Any]:
    return leg_selection_module._leg(action=action, quantity=1, option=option, role=role)


def _compact_structure(
    *,
    source_candidate_id: str,
    strategy: str,
    holding_period_days: int,
    legs: list[Mapping[str, Any]],
    leg_selection_module: Any,
) -> dict[str, Any]:
    policy = lifecycle_policy_for_strategy(strategy)
    net_debit = leg_selection_module._net_mid_debit(legs)
    return {
        "schema_version": SCHEMA_VERSION,
        "source_strategy_candidate_id": source_candidate_id,
        "strategy": strategy,
        "holding_period_days": holding_period_days,
        "lifecycle_policy_id": policy,
        "structure_id": structure_id(source_candidate_id, policy, legs),
        "selected_leg_count": len(legs),
        "selected_legs": list(legs),
        "entry_net_mid_debit": net_debit,
        "entry_net_mid_credit": (-net_debit if net_debit is not None and net_debit < 0 else None),
    }


def _vertical_allowed(legs: list[Mapping[str, Any]], entry: Mapping[str, Any]) -> bool:
    if len(legs) != 2:
        return False
    strikes = [_number(leg.get("strike")) for leg in legs]
    if any(value is None for value in strikes):
        return False
    width = abs(float(strikes[0]) - float(strikes[1]))
    if width <= 0:
        return False
    minimum = _number(entry.get("spread_width_min"))
    maximum = _number(entry.get("spread_width_max"))
    if minimum is not None and width < minimum:
        return False
    if maximum is not None and width > maximum:
        return False
    debit = 0.0
    for leg in legs:
        mid = _number(leg.get("mid_price"))
        if mid is None:
            return False
        debit += mid if str(leg.get("action")).lower() == "buy" else -mid
    max_debit_pct = _number(entry.get("max_debit_pct_of_width"))
    minimum_credit_pct = _number(entry.get("minimum_credit_pct_of_width"))
    if debit > 0 and max_debit_pct is not None and debit / width > max_debit_pct:
        return False
    credit = -debit if debit < 0 else None
    if credit is not None and minimum_credit_pct is not None and credit / width < minimum_credit_pct:
        return False
    return True


def _sample_append(samples: list[dict[str, Any]], row: dict[str, Any], limit: int) -> None:
    if len(samples) < limit:
        samples.append(row)


def summarize_candidate_structures(
    candidate: Mapping[str, Any],
    options: list[Mapping[str, Any]],
    *,
    strategy_map: Mapping[str, Any],
    max_spread_pct: float = 0.50,
    exit_buffer_days: int = 1,
    sample_limit: int = 3,
    leg_selection_module: Any | None = None,
    alignment_module: Any | None = None,
) -> CandidateStructureSummary:
    if leg_selection_module is None:
        from signalforge.engines.strategy_selection import leg_selection as leg_selection_module
    if alignment_module is None:
        from signalforge.engines.strategy_selection import leg_execution_rule_alignment as alignment_module

    strategy = candidate_strategy(candidate)
    if strategy not in SUPPORTED_STRATEGIES:
        return CandidateStructureSummary(0, 0, 0, (), "unsupported_strategy", ("unsupported_strategy",))
    entry = _entry_rules(strategy_map, strategy, alignment_module)
    if entry is None:
        return CandidateStructureSummary(0, 0, 0, (), "execution_rule_missing", ("execution_rule_missing",))
    holding = _integer(candidate.get("holding_period_days"))
    if holding is None or holding <= 0:
        return CandidateStructureSummary(0, 0, 0, (), "holding_period_missing", ("holding_period_missing",))
    cid = candidate_id(candidate)
    groups = _eligible_groups(
        options,
        holding_period_days=holding,
        exit_buffer_days=exit_buffer_days,
        entry=entry,
        leg_selection_module=leg_selection_module,
    )
    if not groups:
        return CandidateStructureSummary(0, 0, 0, (), "no_eligible_expiration", ("no_eligible_expiration",))

    samples: list[dict[str, Any]] = []
    count = 0
    expiration_count = 0

    if strategy in {"long_call", "long_put"}:
        right = "call" if strategy == "long_call" else "put"
        for _, _, group in groups:
            local = 0
            for option in group:
                if not _option_allowed(option, right=right, side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module):
                    continue
                legs = [_leg(option, action="buy", role=strategy, leg_selection_module=leg_selection_module)]
                count += 1
                local += 1
                _sample_append(samples, _compact_structure(source_candidate_id=cid, strategy=strategy, holding_period_days=holding, legs=legs, leg_selection_module=leg_selection_module), sample_limit)
            expiration_count += int(local > 0)

    elif strategy in {"bull_call_debit_spread", "bear_put_debit_spread", "call_credit_spread", "put_credit_spread"}:
        right = "call" if "call" in strategy else "put"
        is_credit = "credit" in strategy
        for _, _, group in groups:
            longs = [o for o in group if _option_allowed(o, right=right, side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            shorts = [o for o in group if _option_allowed(o, right=right, side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            local = 0
            for long_option in longs:
                long_strike = leg_selection_module._strike(long_option)
                if long_strike is None:
                    continue
                for short_option in shorts:
                    short_strike = leg_selection_module._strike(short_option)
                    if short_strike is None or short_option.get("option_symbol") == long_option.get("option_symbol"):
                        continue
                    geometry_ok = (
                        (strategy == "bull_call_debit_spread" and long_strike < short_strike)
                        or (strategy == "bear_put_debit_spread" and long_strike > short_strike)
                        or (strategy == "call_credit_spread" and short_strike < long_strike)
                        or (strategy == "put_credit_spread" and short_strike > long_strike)
                    )
                    if not geometry_ok:
                        continue
                    if is_credit:
                        legs = [
                            _leg(short_option, action="sell", role=f"short_{right}", leg_selection_module=leg_selection_module),
                            _leg(long_option, action="buy", role=f"long_{right}_wing", leg_selection_module=leg_selection_module),
                        ]
                    else:
                        legs = [
                            _leg(long_option, action="buy", role=f"long_{right}", leg_selection_module=leg_selection_module),
                            _leg(short_option, action="sell", role=f"short_{right}", leg_selection_module=leg_selection_module),
                        ]
                    if not _vertical_allowed(legs, entry):
                        continue
                    count += 1
                    local += 1
                    _sample_append(samples, _compact_structure(source_candidate_id=cid, strategy=strategy, holding_period_days=holding, legs=legs, leg_selection_module=leg_selection_module), sample_limit)
            expiration_count += int(local > 0)

    elif strategy == "iron_condor":
        for _, _, group in groups:
            long_puts = [o for o in group if _option_allowed(o, right="put", side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            short_puts = [o for o in group if _option_allowed(o, right="put", side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            short_calls = [o for o in group if _option_allowed(o, right="call", side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            long_calls = [o for o in group if _option_allowed(o, right="call", side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            put_spreads = [(lp, sp) for sp in short_puts for lp in long_puts if (leg_selection_module._strike(lp) is not None and leg_selection_module._strike(sp) is not None and leg_selection_module._strike(lp) < leg_selection_module._strike(sp))]
            call_spreads = [(sc, lc) for sc in short_calls for lc in long_calls if (leg_selection_module._strike(sc) is not None and leg_selection_module._strike(lc) is not None and leg_selection_module._strike(lc) > leg_selection_module._strike(sc))]
            call_spreads.sort(key=lambda pair: leg_selection_module._strike(pair[0]) or float("inf"))
            call_short_strikes = [leg_selection_module._strike(pair[0]) or float("inf") for pair in call_spreads]
            local = 0
            for lp, sp in put_spreads:
                sp_strike = leg_selection_module._strike(sp)
                if sp_strike is None:
                    continue
                first = bisect.bisect_right(call_short_strikes, sp_strike)
                valid_calls = call_spreads[first:]
                local += len(valid_calls)
                for sc, lc in valid_calls:
                    if len(samples) >= sample_limit:
                        break
                    legs = [
                        _leg(lp, action="buy", role="long_put_wing", leg_selection_module=leg_selection_module),
                        _leg(sp, action="sell", role="short_put", leg_selection_module=leg_selection_module),
                        _leg(sc, action="sell", role="short_call", leg_selection_module=leg_selection_module),
                        _leg(lc, action="buy", role="long_call_wing", leg_selection_module=leg_selection_module),
                    ]
                    _sample_append(samples, _compact_structure(source_candidate_id=cid, strategy=strategy, holding_period_days=holding, legs=legs, leg_selection_module=leg_selection_module), sample_limit)
            count += local
            expiration_count += int(local > 0)

    elif strategy == "iron_butterfly":
        for _, _, group in groups:
            long_puts = [o for o in group if _option_allowed(o, right="put", side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            short_puts = [o for o in group if _option_allowed(o, right="put", side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            short_calls = [o for o in group if _option_allowed(o, right="call", side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            long_calls = [o for o in group if _option_allowed(o, right="call", side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            puts_by_strike: dict[float, list[Mapping[str, Any]]] = {}
            calls_by_strike: dict[float, list[Mapping[str, Any]]] = {}
            for option in short_puts:
                strike = leg_selection_module._strike(option)
                if strike is not None:
                    puts_by_strike.setdefault(strike, []).append(option)
            for option in short_calls:
                strike = leg_selection_module._strike(option)
                if strike is not None:
                    calls_by_strike.setdefault(strike, []).append(option)
            local = 0
            for body in sorted(set(puts_by_strike) & set(calls_by_strike)):
                p_wings = [o for o in long_puts if (leg_selection_module._strike(o) is not None and leg_selection_module._strike(o) < body)]
                c_wings = [o for o in long_calls if (leg_selection_module._strike(o) is not None and leg_selection_module._strike(o) > body)]
                combinations = len(puts_by_strike[body]) * len(calls_by_strike[body]) * len(p_wings) * len(c_wings)
                local += combinations
                if combinations and len(samples) < sample_limit:
                    for sp in puts_by_strike[body]:
                        for sc in calls_by_strike[body]:
                            for lp in p_wings:
                                for lc in c_wings:
                                    legs = [
                                        _leg(lp, action="buy", role="long_put_wing", leg_selection_module=leg_selection_module),
                                        _leg(sp, action="sell", role="short_put_body", leg_selection_module=leg_selection_module),
                                        _leg(sc, action="sell", role="short_call_body", leg_selection_module=leg_selection_module),
                                        _leg(lc, action="buy", role="long_call_wing", leg_selection_module=leg_selection_module),
                                    ]
                                    _sample_append(samples, _compact_structure(source_candidate_id=cid, strategy=strategy, holding_period_days=holding, legs=legs, leg_selection_module=leg_selection_module), sample_limit)
                                    if len(samples) >= sample_limit:
                                        break
                                if len(samples) >= sample_limit:
                                    break
                            if len(samples) >= sample_limit:
                                break
                        if len(samples) >= sample_limit:
                            break
            count += local
            expiration_count += int(local > 0)

    elif strategy in {"calendar_spread", "diagonal_spread"}:
        direction = None
        if strategy == "diagonal_spread":
            direction = leg_selection_module._feature_native_diagonal_direction(candidate)
            right_filter = direction.get("right")
            if right_filter not in {"call", "put"}:
                return CandidateStructureSummary(0, 0, 0, (), "direction_missing", ("direction_missing",))
        else:
            right_filter = None
        pairs = leg_selection_module._term_pair_candidates(
            candidate=candidate,
            options=options,
            holding_period_days=holding,
            exit_buffer_days=exit_buffer_days,
        )
        for front_exp, back_exp, front_group, back_group, _ in pairs:
            local = 0
            rights = [right_filter] if right_filter else ["call", "put"]
            for right in rights:
                front = [o for o in front_group if _option_allowed(o, right=right, side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
                back = [o for o in back_group if _option_allowed(o, right=right, side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
                if strategy == "calendar_spread":
                    front_by_strike: dict[float, list[Mapping[str, Any]]] = {}
                    back_by_strike: dict[float, list[Mapping[str, Any]]] = {}
                    for o in front:
                        strike = leg_selection_module._strike(o)
                        if strike is not None:
                            front_by_strike.setdefault(strike, []).append(o)
                    for o in back:
                        strike = leg_selection_module._strike(o)
                        if strike is not None:
                            back_by_strike.setdefault(strike, []).append(o)
                    for strike in sorted(set(front_by_strike) & set(back_by_strike)):
                        local += len(front_by_strike[strike]) * len(back_by_strike[strike])
                        if len(samples) < sample_limit:
                            for sf in front_by_strike[strike]:
                                for lb in back_by_strike[strike]:
                                    legs = [
                                        _leg(sf, action="sell", role=f"short_front_{right}", leg_selection_module=leg_selection_module),
                                        _leg(lb, action="buy", role=f"long_back_{right}", leg_selection_module=leg_selection_module),
                                    ]
                                    _sample_append(samples, _compact_structure(source_candidate_id=cid, strategy=strategy, holding_period_days=holding, legs=legs, leg_selection_module=leg_selection_module), sample_limit)
                                    if len(samples) >= sample_limit:
                                        break
                                if len(samples) >= sample_limit:
                                    break
                else:
                    for lb in back:
                        back_strike = leg_selection_module._strike(lb)
                        if back_strike is None:
                            continue
                        eligible_front = [sf for sf in front if (leg_selection_module._strike(sf) is not None and ((right == "call" and leg_selection_module._strike(sf) > back_strike) or (right == "put" and leg_selection_module._strike(sf) < back_strike)))]
                        local += len(eligible_front)
                        for sf in eligible_front:
                            if len(samples) >= sample_limit:
                                break
                            role = "short_front_higher_strike_call" if right == "call" else "short_front_lower_strike_put"
                            legs = [
                                _leg(lb, action="buy", role=f"long_back_{right}", leg_selection_module=leg_selection_module),
                                _leg(sf, action="sell", role=role, leg_selection_module=leg_selection_module),
                            ]
                            _sample_append(samples, _compact_structure(source_candidate_id=cid, strategy=strategy, holding_period_days=holding, legs=legs, leg_selection_module=leg_selection_module), sample_limit)
            count += local
            expiration_count += int(local > 0)

    leg_count = 4 if strategy in {"iron_condor", "iron_butterfly"} else 2 if strategy not in {"long_call", "long_put"} else 1
    return CandidateStructureSummary(
        structure_count=count,
        leg_row_count=count * leg_count,
        expiration_count_with_structures=expiration_count,
        sample_structures=tuple(samples),
        enumeration_state="enumerated" if count else "no_rule_compliant_structure",
        block_reasons=() if count else ("no_rule_compliant_structure",),
    )


def control_is_rule_compliant(
    candidate: Mapping[str, Any],
    control_row: Mapping[str, Any],
    options: list[Mapping[str, Any]],
    *,
    strategy_map: Mapping[str, Any],
    max_spread_pct: float = 0.50,
    exit_buffer_days: int = 1,
    leg_selection_module: Any | None = None,
    alignment_module: Any | None = None,
) -> tuple[bool, list[str]]:
    if leg_selection_module is None:
        from signalforge.engines.strategy_selection import leg_selection as leg_selection_module
    if alignment_module is None:
        from signalforge.engines.strategy_selection import leg_execution_rule_alignment as alignment_module
    strategy = candidate_strategy(candidate)
    entry = _entry_rules(strategy_map, strategy, alignment_module)
    if entry is None:
        return False, ["execution_rule_missing"]
    legs = control_row.get("selected_legs")
    if not isinstance(legs, list) or not legs:
        return False, ["control_selected_legs_missing"]
    option_symbols = {str(o.get("option_symbol")) for o in options if o.get("option_symbol")}
    missing = [str(leg.get("option_symbol")) for leg in legs if str(leg.get("option_symbol")) not in option_symbols]
    if missing:
        return False, ["control_contract_missing_from_entry_option_group"]
    validation_input = dict(control_row)
    validation_input["leg_selection_state"] = "selected"
    validation_input["strategy"] = strategy
    validation = alignment_module.validate_selected_structure_against_execution_rules(validation_input, base_strategy_map=strategy_map)
    reasons = list(validation.get("block_reasons") or [])
    if validation.get("is_valid") is not True:
        return False, reasons or ["control_execution_rule_validation_failed"]
    holding = _integer(candidate.get("holding_period_days")) or 0
    minimum_dte = holding + exit_buffer_days
    if any((_integer(leg.get("dte")) or -1) < minimum_dte for leg in legs):
        return False, ["control_expiration_before_exit_horizon"]
    return True, []


def iter_candidate_structures(
    candidate: Mapping[str, Any],
    options: list[Mapping[str, Any]],
    *,
    strategy_map: Mapping[str, Any],
    max_spread_pct: float = 0.50,
    exit_buffer_days: int = 1,
    leg_selection_module: Any | None = None,
    alignment_module: Any | None = None,
) -> Iterable[dict[str, Any]]:
    """Yield every structure counted by ``summarize_candidate_structures``.

    This is deliberately a bounded construction-contract enumeration.  It does
    not apply outcome, expectancy-sign, map-status, or sample-size filters.
    """
    if leg_selection_module is None:
        from signalforge.engines.strategy_selection import leg_selection as leg_selection_module
    if alignment_module is None:
        from signalforge.engines.strategy_selection import leg_execution_rule_alignment as alignment_module

    strategy = candidate_strategy(candidate)
    if strategy not in SUPPORTED_STRATEGIES:
        return
    entry = _entry_rules(strategy_map, strategy, alignment_module)
    if entry is None:
        return
    holding = _integer(candidate.get("holding_period_days"))
    if holding is None or holding <= 0:
        return
    cid = candidate_id(candidate)
    groups = _eligible_groups(
        options,
        holding_period_days=holding,
        exit_buffer_days=exit_buffer_days,
        entry=entry,
        leg_selection_module=leg_selection_module,
    )
    if not groups:
        return

    def emit(legs: list[Mapping[str, Any]]) -> dict[str, Any]:
        return _compact_structure(
            source_candidate_id=cid,
            strategy=strategy,
            holding_period_days=holding,
            legs=legs,
            leg_selection_module=leg_selection_module,
        )

    if strategy in {"long_call", "long_put"}:
        right = "call" if strategy == "long_call" else "put"
        for _, _, group in groups:
            for option in group:
                if _option_allowed(option, right=right, side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module):
                    yield emit([_leg(option, action="buy", role=strategy, leg_selection_module=leg_selection_module)])
        return

    if strategy in {"bull_call_debit_spread", "bear_put_debit_spread", "call_credit_spread", "put_credit_spread"}:
        right = "call" if "call" in strategy else "put"
        is_credit = "credit" in strategy
        for _, _, group in groups:
            longs = [o for o in group if _option_allowed(o, right=right, side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            shorts = [o for o in group if _option_allowed(o, right=right, side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            for long_option in longs:
                long_strike = leg_selection_module._strike(long_option)
                if long_strike is None:
                    continue
                for short_option in shorts:
                    short_strike = leg_selection_module._strike(short_option)
                    if short_strike is None or short_option.get("option_symbol") == long_option.get("option_symbol"):
                        continue
                    geometry_ok = (
                        (strategy == "bull_call_debit_spread" and long_strike < short_strike)
                        or (strategy == "bear_put_debit_spread" and long_strike > short_strike)
                        or (strategy == "call_credit_spread" and short_strike < long_strike)
                        or (strategy == "put_credit_spread" and short_strike > long_strike)
                    )
                    if not geometry_ok:
                        continue
                    if is_credit:
                        legs = [
                            _leg(short_option, action="sell", role=f"short_{right}", leg_selection_module=leg_selection_module),
                            _leg(long_option, action="buy", role=f"long_{right}_wing", leg_selection_module=leg_selection_module),
                        ]
                    else:
                        legs = [
                            _leg(long_option, action="buy", role=f"long_{right}", leg_selection_module=leg_selection_module),
                            _leg(short_option, action="sell", role=f"short_{right}", leg_selection_module=leg_selection_module),
                        ]
                    if _vertical_allowed(legs, entry):
                        yield emit(legs)
        return

    if strategy == "iron_condor":
        for _, _, group in groups:
            long_puts = [o for o in group if _option_allowed(o, right="put", side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            short_puts = [o for o in group if _option_allowed(o, right="put", side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            short_calls = [o for o in group if _option_allowed(o, right="call", side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            long_calls = [o for o in group if _option_allowed(o, right="call", side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            put_spreads = [(lp, sp) for sp in short_puts for lp in long_puts if (leg_selection_module._strike(lp) is not None and leg_selection_module._strike(sp) is not None and leg_selection_module._strike(lp) < leg_selection_module._strike(sp))]
            call_spreads = [(sc, lc) for sc in short_calls for lc in long_calls if (leg_selection_module._strike(sc) is not None and leg_selection_module._strike(lc) is not None and leg_selection_module._strike(lc) > leg_selection_module._strike(sc))]
            call_spreads.sort(key=lambda pair: leg_selection_module._strike(pair[0]) or float("inf"))
            call_short_strikes = [leg_selection_module._strike(pair[0]) or float("inf") for pair in call_spreads]
            for lp, sp in put_spreads:
                sp_strike = leg_selection_module._strike(sp)
                if sp_strike is None:
                    continue
                for sc, lc in call_spreads[bisect.bisect_right(call_short_strikes, sp_strike):]:
                    yield emit([
                        _leg(lp, action="buy", role="long_put_wing", leg_selection_module=leg_selection_module),
                        _leg(sp, action="sell", role="short_put", leg_selection_module=leg_selection_module),
                        _leg(sc, action="sell", role="short_call", leg_selection_module=leg_selection_module),
                        _leg(lc, action="buy", role="long_call_wing", leg_selection_module=leg_selection_module),
                    ])
        return

    if strategy == "iron_butterfly":
        for _, _, group in groups:
            long_puts = [o for o in group if _option_allowed(o, right="put", side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            short_puts = [o for o in group if _option_allowed(o, right="put", side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            short_calls = [o for o in group if _option_allowed(o, right="call", side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            long_calls = [o for o in group if _option_allowed(o, right="call", side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
            puts_by_strike: dict[float, list[Mapping[str, Any]]] = {}
            calls_by_strike: dict[float, list[Mapping[str, Any]]] = {}
            for option in short_puts:
                strike = leg_selection_module._strike(option)
                if strike is not None:
                    puts_by_strike.setdefault(strike, []).append(option)
            for option in short_calls:
                strike = leg_selection_module._strike(option)
                if strike is not None:
                    calls_by_strike.setdefault(strike, []).append(option)
            for body in sorted(set(puts_by_strike) & set(calls_by_strike)):
                p_wings = [o for o in long_puts if (leg_selection_module._strike(o) is not None and leg_selection_module._strike(o) < body)]
                c_wings = [o for o in long_calls if (leg_selection_module._strike(o) is not None and leg_selection_module._strike(o) > body)]
                for sp in puts_by_strike[body]:
                    for sc in calls_by_strike[body]:
                        for lp in p_wings:
                            for lc in c_wings:
                                yield emit([
                                    _leg(lp, action="buy", role="long_put_wing", leg_selection_module=leg_selection_module),
                                    _leg(sp, action="sell", role="short_put_body", leg_selection_module=leg_selection_module),
                                    _leg(sc, action="sell", role="short_call_body", leg_selection_module=leg_selection_module),
                                    _leg(lc, action="buy", role="long_call_wing", leg_selection_module=leg_selection_module),
                                ])
        return

    if strategy in {"calendar_spread", "diagonal_spread"}:
        if strategy == "diagonal_spread":
            direction = leg_selection_module._feature_native_diagonal_direction(candidate)
            right_filter = direction.get("right")
            if right_filter not in {"call", "put"}:
                return
        else:
            right_filter = None
        pairs = leg_selection_module._term_pair_candidates(
            candidate=candidate,
            options=options,
            holding_period_days=holding,
            exit_buffer_days=exit_buffer_days,
        )
        for _, _, front_group, back_group, _ in pairs:
            rights = [right_filter] if right_filter else ["call", "put"]
            for right in rights:
                front = [o for o in front_group if _option_allowed(o, right=right, side="short", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
                back = [o for o in back_group if _option_allowed(o, right=right, side="long", entry=entry, max_spread_pct=max_spread_pct, leg_selection_module=leg_selection_module)]
                if strategy == "calendar_spread":
                    front_by_strike: dict[float, list[Mapping[str, Any]]] = {}
                    back_by_strike: dict[float, list[Mapping[str, Any]]] = {}
                    for option in front:
                        strike = leg_selection_module._strike(option)
                        if strike is not None:
                            front_by_strike.setdefault(strike, []).append(option)
                    for option in back:
                        strike = leg_selection_module._strike(option)
                        if strike is not None:
                            back_by_strike.setdefault(strike, []).append(option)
                    for strike in sorted(set(front_by_strike) & set(back_by_strike)):
                        for short_front in front_by_strike[strike]:
                            for long_back in back_by_strike[strike]:
                                yield emit([
                                    _leg(short_front, action="sell", role=f"short_front_{right}", leg_selection_module=leg_selection_module),
                                    _leg(long_back, action="buy", role=f"long_back_{right}", leg_selection_module=leg_selection_module),
                                ])
                else:
                    for long_back in back:
                        back_strike = leg_selection_module._strike(long_back)
                        if back_strike is None:
                            continue
                        for short_front in front:
                            front_strike = leg_selection_module._strike(short_front)
                            if front_strike is None:
                                continue
                            if not ((right == "call" and front_strike > back_strike) or (right == "put" and front_strike < back_strike)):
                                continue
                            role = "short_front_higher_strike_call" if right == "call" else "short_front_lower_strike_put"
                            yield emit([
                                _leg(long_back, action="buy", role=f"long_back_{right}", leg_selection_module=leg_selection_module),
                                _leg(short_front, action="sell", role=role, leg_selection_module=leg_selection_module),
                            ])
        return
