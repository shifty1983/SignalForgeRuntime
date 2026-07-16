from __future__ import annotations

import argparse
import copy
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence


DEFAULT_CANONICAL_ROOT = Path("data/canonical/signalforge_pipeline")
DEFAULT_CONFIG_PATH = Path("config/daily_core_decision_v2.json")
DEFAULT_OUTPUT_ROOT = Path("artifacts/exact_execution_capacity_replays")
DEFAULT_SCENARIOS = (2, 3, 5, 10)

RECOVERABLE_EXECUTION_BLOCKER = re.compile(
    r"^leg_\d+_(?:volume_below_minimum|open_interest_below_minimum|spread_above_limit)$"
)

CAPACITY_POLICIES: dict[str, dict[str, Any]] = {
    "strict_binary": {
        "max_contracts": None,
        "volume_fraction": None,
        "oi_fraction": None,
        "allow_recoverable_execution_blockers": False,
    },
    "strict_conservative": {
        "max_contracts": 25,
        "volume_fraction": 0.25,
        "oi_fraction": 0.10,
        "allow_recoverable_execution_blockers": False,
    },
    "strict_balanced": {
        "max_contracts": 50,
        "volume_fraction": 0.50,
        "oi_fraction": 0.25,
        "allow_recoverable_execution_blockers": False,
    },
    "strict_permissive": {
        "max_contracts": 100,
        "volume_fraction": 1.00,
        "oi_fraction": 0.50,
        "allow_recoverable_execution_blockers": False,
    },
    "hybrid_conservative": {
        "max_contracts": 25,
        "volume_fraction": 0.25,
        "oi_fraction": 0.10,
        "allow_recoverable_execution_blockers": True,
        "capacity_scope": "recoverable_blocked_trades_only",
    },
    "hybrid_balanced": {
        "max_contracts": 50,
        "volume_fraction": 0.50,
        "oi_fraction": 0.25,
        "allow_recoverable_execution_blockers": True,
        "capacity_scope": "recoverable_blocked_trades_only",
    },
    "hybrid_permissive": {
        "max_contracts": 100,
        "volume_fraction": 1.00,
        "oi_fraction": 0.50,
        "allow_recoverable_execution_blockers": True,
        "capacity_scope": "recoverable_blocked_trades_only",
    },
    "conservative": {
        "max_contracts": 25,
        "volume_fraction": 0.25,
        "oi_fraction": 0.10,
        "allow_recoverable_execution_blockers": True,
    },
    "balanced": {
        "max_contracts": 50,
        "volume_fraction": 0.50,
        "oi_fraction": 0.25,
        "allow_recoverable_execution_blockers": True,
    },
    "permissive": {
        "max_contracts": 100,
        "volume_fraction": 1.00,
        "oi_fraction": 0.50,
        "allow_recoverable_execution_blockers": True,
    },
}


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object: {path}")
    return value


def iter_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                value = json.loads(stripped)
            except json.JSONDecodeError as error:
                raise RuntimeError(
                    f"Invalid JSONL at {path}:{line_number}"
                ) from error
            if not isinstance(value, dict):
                raise RuntimeError(
                    f"Expected a JSON object at {path}:{line_number}"
                )
            yield value


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return list(iter_jsonl(path))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(value, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True, default=str))
            handle.write("\n")
    temporary.replace(path)


def resolve_repo_path(repo_root: Path, value: str | Path) -> Path:
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = repo_root / candidate
    return candidate.resolve()


def require_file(path: Path, label: str) -> Path:
    if not path.is_file():
        raise FileNotFoundError(f"{label} not found: {path}")
    return path


def find_file(root: Path, filename: str) -> Path:
    exact = root / filename
    if exact.is_file():
        return exact
    matches = sorted(root.rglob(filename)) if root.exists() else []
    if len(matches) != 1:
        raise RuntimeError(
            f"Could not uniquely resolve {filename} under {root}; matches={matches}"
        )
    return matches[0]


def text(value: Any) -> str:
    return str(value or "").strip()


def as_float(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def as_int(value: Any) -> int | None:
    parsed = as_float(value)
    if parsed is None or not float(parsed).is_integer():
        return None
    return int(parsed)


def as_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if item not in (None, "")]
    if value in (None, ""):
        return []
    return [str(value)]


def row_identity(row: Mapping[str, Any]) -> str:
    trade_key = text(row.get("trade_key"))
    if trade_key:
        return f"trade_key:{trade_key}"

    sequence_id = text(row.get("sequence_id"))
    if sequence_id:
        return f"sequence_id:{sequence_id}"

    decision_date = text(
        row.get("decision_date")
        or row.get("quote_date")
        or row.get("date")
    )
    symbol = text(
        row.get("symbol")
        or row.get("underlying_symbol")
        or row.get("asset_symbol")
    ).upper()
    strategy = text(
        row.get("selected_strategy")
        or row.get("strategy")
        or row.get("strategy_name")
    ).lower()

    if decision_date and symbol and strategy:
        return f"fallback:{decision_date}|{symbol}|{strategy}"

    raise RuntimeError(
        "Unable to construct a stable trade identity: "
        + json.dumps(dict(row), sort_keys=True, default=str)[:1000]
    )


def replay_sort_key(row: Mapping[str, Any]) -> tuple[int, str, str, str]:
    replay_index = as_int(row.get("replay_index"))
    return (
        replay_index if replay_index is not None else 999999999,
        text(row.get("decision_date") or "9999-12-31"),
        text(row.get("symbol") or "ZZZ"),
        text(row.get("selected_strategy") or "ZZZ"),
    )


def selected_strategy(row: Mapping[str, Any]) -> str:
    return text(
        row.get("selected_strategy")
        or row.get("strategy")
        or row.get("strategy_name")
    ).lower()


def recoverable_blockers(blockers: Sequence[str]) -> list[str]:
    return sorted(
        reason
        for reason in blockers
        if RECOVERABLE_EXECUTION_BLOCKER.fullmatch(reason)
    )


def hard_blockers(blockers: Sequence[str]) -> list[str]:
    return sorted(
        reason
        for reason in blockers
        if not RECOVERABLE_EXECUTION_BLOCKER.fullmatch(reason)
    )


def execution_entry_max_loss_per_contract(
    *,
    price_kind: str,
    fill_price: float,
    width: float | None,
) -> float | None:
    if fill_price <= 0:
        return None

    if price_kind == "net_debit":
        return fill_price * 100.0

    if price_kind == "net_credit":
        if width is None or width <= 0:
            return None
        max_loss = (width - fill_price) * 100.0
        return max_loss if max_loss > 0 else None

    return None


def entry_concession_per_contract(
    *,
    price_kind: str,
    midpoint_price: float,
    fill_price: float,
) -> float | None:
    if price_kind == "net_debit":
        return max(fill_price - midpoint_price, 0.0) * 100.0

    if price_kind == "net_credit":
        return max(midpoint_price - fill_price, 0.0) * 100.0

    return None


def theoretical_pnl_bounds(
    *,
    strategy: str,
    price_kind: str,
    fill_price: float,
    width: float | None,
    actual_max_loss_per_contract: float,
) -> tuple[float, float | None]:
    minimum = -actual_max_loss_per_contract

    if price_kind == "net_credit":
        return minimum, fill_price * 100.0

    if (
        price_kind == "net_debit"
        and width is not None
        and width > fill_price
        and strategy
        in {
            "bull_call_debit_spread",
            "bear_put_debit_spread",
        }
    ):
        return minimum, (width - fill_price) * 100.0

    return minimum, None


def execution_adjusted_pnl_per_contract(
    *,
    strategy: str,
    realized_return: float,
    midpoint_max_loss_per_contract: float,
    price_kind: str,
    midpoint_price: float,
    fill_price: float,
    width: float | None,
    actual_max_loss_per_contract: float,
) -> tuple[float, dict[str, Any]]:
    midpoint_pnl = realized_return * midpoint_max_loss_per_contract
    concession = entry_concession_per_contract(
        price_kind=price_kind,
        midpoint_price=midpoint_price,
        fill_price=fill_price,
    )
    if concession is None:
        raise RuntimeError(f"Unsupported price kind: {price_kind}")

    raw_pnl = midpoint_pnl - concession
    minimum, maximum = theoretical_pnl_bounds(
        strategy=strategy,
        price_kind=price_kind,
        fill_price=fill_price,
        width=width,
        actual_max_loss_per_contract=actual_max_loss_per_contract,
    )
    bounded_pnl = max(raw_pnl, minimum)
    if maximum is not None:
        bounded_pnl = min(bounded_pnl, maximum)

    return bounded_pnl, {
        "midpoint_pnl_per_contract": midpoint_pnl,
        "entry_concession_per_contract": concession,
        "raw_execution_adjusted_pnl_per_contract": raw_pnl,
        "minimum_theoretical_pnl_per_contract": minimum,
        "maximum_theoretical_pnl_per_contract": maximum,
        "pnl_was_bounded": abs(bounded_pnl - raw_pnl) > 1e-9,
    }


def minimum_leg_liquidity(
    legs: Sequence[Mapping[str, Any]],
) -> tuple[float | None, float | None]:
    if not legs:
        return None, None

    volumes: list[float] = []
    open_interests: list[float] = []

    for leg in legs:
        volume = as_float(leg.get("volume"))
        open_interest = as_float(leg.get("open_interest"))
        if volume is None or open_interest is None:
            return None, None
        volumes.append(volume)
        open_interests.append(open_interest)

    return min(volumes), min(open_interests)


def capacity_quantity(
    *,
    risk_quantity: int,
    minimum_volume: float | None,
    minimum_open_interest: float | None,
    policy: Mapping[str, Any],
) -> tuple[int, dict[str, Any]]:
    if risk_quantity <= 0:
        return 0, {
            "risk_quantity": risk_quantity,
            "capacity_caps": [],
            "capacity_state": "risk_budget_below_one_contract",
        }

    caps: list[tuple[str, int]] = [("risk_quantity", risk_quantity)]

    max_contracts = policy.get("max_contracts")
    if max_contracts is not None:
        caps.append(("max_contracts", int(max_contracts)))

    volume_fraction = as_float(policy.get("volume_fraction"))
    if volume_fraction is not None:
        if minimum_volume is None or minimum_volume <= 0:
            return 0, {
                "risk_quantity": risk_quantity,
                "capacity_caps": caps,
                "capacity_state": "missing_or_zero_minimum_leg_volume",
            }
        caps.append(
            (
                "volume_fraction",
                max(math.floor(minimum_volume * volume_fraction), 0),
            )
        )

    oi_fraction = as_float(policy.get("oi_fraction"))
    if oi_fraction is not None:
        if minimum_open_interest is None or minimum_open_interest <= 0:
            return 0, {
                "risk_quantity": risk_quantity,
                "capacity_caps": caps,
                "capacity_state": "missing_or_zero_minimum_leg_open_interest",
            }
        caps.append(
            (
                "open_interest_fraction",
                max(math.floor(minimum_open_interest * oi_fraction), 0),
            )
        )

    final_quantity = min(value for _, value in caps)
    limiting_reasons = sorted(
        name for name, value in caps if value == final_quantity
    )

    return final_quantity, {
        "risk_quantity": risk_quantity,
        "capacity_caps": [
            {"source": name, "quantity": value}
            for name, value in caps
        ],
        "limiting_capacity_sources": limiting_reasons,
        "capacity_state": (
            "capacity_available"
            if final_quantity > 0
            else "capacity_below_one_contract"
        ),
    }


def build_skip_row(
    *,
    template: Mapping[str, Any],
    replay_index: int,
    policy_name: str,
    scenario_max_return: float,
    reasons: Sequence[str],
    equity_before_trade: float,
    translation_row: Mapping[str, Any] | None,
) -> dict[str, Any]:
    return {
        "position_sizing_id": (
            f"exact_execution_{policy_name}_{scenario_max_return:g}_{replay_index:08d}"
        ),
        "replay_index": replay_index,
        "sizing_state": "skipped",
        "sizing_skip_reasons": sorted(set(str(reason) for reason in reasons)),
        "sequence_id": template.get("sequence_id"),
        "sequence_index": template.get("sequence_index"),
        "trade_key": template.get("trade_key"),
        "decision_date": template.get("decision_date"),
        "outcome_availability_date": template.get("outcome_availability_date"),
        "selected_outcome_availability_date": template.get(
            "selected_outcome_availability_date"
        ),
        "portfolio_realization_date": template.get("portfolio_realization_date"),
        "realization_date_source": template.get("realization_date_source"),
        "symbol": template.get("symbol"),
        "selected_strategy": template.get("selected_strategy"),
        "source_realized_return": template.get("realized_return"),
        "realized_return": None,
        "equity_before_trade": equity_before_trade,
        "equity_after_trade": equity_before_trade,
        "risk_budget_dollars": None,
        "position_risk_dollars": None,
        "realized_pnl_dollars": None,
        "execution_policy": policy_name,
        "scenario_max_realized_return": scenario_max_return,
        "translation_state": (
            translation_row.get("translation_state")
            if translation_row is not None
            else None
        ),
        "translation_blockers": (
            list(translation_row.get("translation_blockers") or [])
            if translation_row is not None
            else []
        ),
    }


def run_sequential_policy_replay(
    *,
    templates: Sequence[Mapping[str, Any]],
    translations: Mapping[str, Mapping[str, Any]],
    policy_name: str,
    policy: Mapping[str, Any],
    scenario_max_return: float,
    starting_equity: float,
    risk_per_trade_pct: float,
    max_trade_risk_dollars: float,
    min_realized_return: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    current_equity = float(starting_equity)
    rows: list[dict[str, Any]] = []
    skip_counts: Counter[str] = Counter()
    strategy_pnl: defaultdict[str, float] = defaultdict(float)
    blocker_counts: Counter[str] = Counter()
    capacity_state_counts: Counter[str] = Counter()
    pnl_bound_count = 0

    for replay_index, template in enumerate(templates, start=1):
        identity = row_identity(template)
        translated = translations.get(identity)
        reasons: list[str] = []
        realized_return = as_float(template.get("realized_return"))

        if realized_return is None or not math.isfinite(realized_return):
            reasons.append("missing_or_invalid_realized_return")
        elif realized_return < min_realized_return:
            reasons.append("realized_return_below_min_bound")
        elif realized_return > scenario_max_return:
            reasons.append("realized_return_above_max_bound")

        if current_equity <= 0:
            reasons.append("portfolio_equity_depleted_before_trade")

        if translated is None:
            reasons.append("missing_static_execution_translation")

        translation_blockers = (
            sorted(set(as_list(translated.get("translation_blockers"))))
            if translated is not None
            else []
        )
        for blocker in translation_blockers:
            blocker_counts[blocker] += 1

        recoverable = recoverable_blockers(translation_blockers)
        hard = hard_blockers(translation_blockers)

        allow_recoverable = bool(
            policy.get("allow_recoverable_execution_blockers")
        )
        if hard:
            reasons.extend(f"hard_execution_blocker:{reason}" for reason in hard)
        if recoverable and not allow_recoverable:
            reasons.extend(
                f"strict_execution_blocker:{reason}" for reason in recoverable
            )

        if reasons:
            for reason in reasons:
                skip_counts[reason] += 1
            rows.append(
                build_skip_row(
                    template=template,
                    replay_index=replay_index,
                    policy_name=policy_name,
                    scenario_max_return=scenario_max_return,
                    reasons=reasons,
                    equity_before_trade=current_equity,
                    translation_row=translated,
                )
            )
            continue

        assert translated is not None
        assert realized_return is not None

        instruction = translated.get("price_instruction")
        if not isinstance(instruction, Mapping):
            instruction = {}

        price_kind = text(instruction.get("price_kind")).lower()
        midpoint_price = as_float(instruction.get("mid_price"))
        fill_price = as_float(instruction.get("initial_limit_price"))
        width = as_float(translated.get("defined_risk_width"))
        midpoint_max_loss = as_float(
            translated.get("max_loss_per_contract_dollars")
        )
        multiplier = as_float(
            translated.get("strategy_position_size_multiplier")
        )
        if multiplier is None:
            multiplier = 1.0

        risk_rules = translated.get("risk_rules")
        if not isinstance(risk_rules, Mapping):
            risk_rules = {}
        max_risk_pct = as_float(risk_rules.get("max_risk_per_trade_pct"))

        required_values = {
            "price_kind": price_kind if price_kind else None,
            "midpoint_price": midpoint_price,
            "fill_price": fill_price,
            "midpoint_max_loss": midpoint_max_loss,
        }
        missing_fields = [
            field
            for field, value in required_values.items()
            if value is None
        ]
        if missing_fields:
            reasons = [
                f"missing_execution_field:{field}" for field in missing_fields
            ]
            for reason in reasons:
                skip_counts[reason] += 1
            rows.append(
                build_skip_row(
                    template=template,
                    replay_index=replay_index,
                    policy_name=policy_name,
                    scenario_max_return=scenario_max_return,
                    reasons=reasons,
                    equity_before_trade=current_equity,
                    translation_row=translated,
                )
            )
            continue

        assert midpoint_price is not None
        assert fill_price is not None
        assert midpoint_max_loss is not None

        actual_max_loss = execution_entry_max_loss_per_contract(
            price_kind=price_kind,
            fill_price=fill_price,
            width=width,
        )
        if actual_max_loss is None or actual_max_loss <= 0:
            reason = "invalid_initial_limit_max_loss_per_contract"
            skip_counts[reason] += 1
            rows.append(
                build_skip_row(
                    template=template,
                    replay_index=replay_index,
                    policy_name=policy_name,
                    scenario_max_return=scenario_max_return,
                    reasons=[reason],
                    equity_before_trade=current_equity,
                    translation_row=translated,
                )
            )
            continue

        target_risk = min(
            max(current_equity * risk_per_trade_pct, 0.0),
            max_trade_risk_dollars,
        )
        adjusted_budget = target_risk * multiplier
        if max_risk_pct is not None:
            adjusted_budget = min(
                adjusted_budget,
                current_equity * max_risk_pct * multiplier,
            )

        risk_quantity = math.floor(adjusted_budget / actual_max_loss)

        legs = translated.get("selected_legs")
        if not isinstance(legs, list):
            legs = []
        minimum_volume, minimum_oi = minimum_leg_liquidity(
            [leg for leg in legs if isinstance(leg, Mapping)]
        )

        capacity_scope = text(
            policy.get("capacity_scope") or "all_eligible_trades"
        ).lower()

        apply_capacity = not (
            capacity_scope == "recoverable_blocked_trades_only"
            and not recoverable
        )

        if apply_capacity:
            final_quantity, capacity_diagnostics = capacity_quantity(
                risk_quantity=risk_quantity,
                minimum_volume=minimum_volume,
                minimum_open_interest=minimum_oi,
                policy=policy,
            )
        else:
            final_quantity = risk_quantity
            capacity_diagnostics = {
                "risk_quantity": risk_quantity,
                "capacity_caps": [
                    {
                        "source": "risk_quantity",
                        "quantity": risk_quantity,
                    }
                ],
                "limiting_capacity_sources": ["risk_quantity"],
                "capacity_state": (
                    "capacity_not_applied_to_clean_trade"
                    if risk_quantity > 0
                    else "risk_budget_below_one_contract"
                ),
                "capacity_scope": capacity_scope,
            }

        capacity_state_counts[capacity_diagnostics["capacity_state"]] += 1

        if final_quantity < 1:
            reason = (
                "capacity_or_risk_budget_below_one_contract:"
                + capacity_diagnostics["capacity_state"]
            )
            skip_counts[reason] += 1
            rows.append(
                build_skip_row(
                    template=template,
                    replay_index=replay_index,
                    policy_name=policy_name,
                    scenario_max_return=scenario_max_return,
                    reasons=[reason],
                    equity_before_trade=current_equity,
                    translation_row=translated,
                )
            )
            continue

        pnl_per_contract, pnl_diagnostics = (
            execution_adjusted_pnl_per_contract(
                strategy=selected_strategy(template),
                realized_return=realized_return,
                midpoint_max_loss_per_contract=midpoint_max_loss,
                price_kind=price_kind,
                midpoint_price=midpoint_price,
                fill_price=fill_price,
                width=width,
                actual_max_loss_per_contract=actual_max_loss,
            )
        )
        if pnl_diagnostics["pnl_was_bounded"]:
            pnl_bound_count += 1

        position_risk = final_quantity * actual_max_loss
        realized_pnl = final_quantity * pnl_per_contract
        equity_before = current_equity
        equity_after = equity_before + realized_pnl
        current_equity = equity_after

        execution_realized_return = (
            realized_pnl / position_risk if position_risk > 0 else None
        )
        strategy = selected_strategy(template)
        strategy_pnl[strategy] += realized_pnl

        row = copy.deepcopy(dict(template))
        row.update(
            {
                "position_sizing_id": (
                    f"exact_execution_{policy_name}_{scenario_max_return:g}_{replay_index:08d}"
                ),
                "replay_index": replay_index,
                "sizing_state": "sized",
                "sizing_skip_reasons": [],
                "source_realized_return": realized_return,
                "realized_return": execution_realized_return,
                "equity_before_trade": equity_before,
                "risk_per_trade_pct": risk_per_trade_pct,
                "risk_budget_dollars": target_risk,
                "max_trade_risk_dollars": max_trade_risk_dollars,
                "position_risk_dollars": position_risk,
                "realized_pnl_dollars": realized_pnl,
                "equity_after_trade": equity_after,
                "execution_policy": policy_name,
                "scenario_max_realized_return": scenario_max_return,
                "translation_state": translated.get("translation_state"),
                "translation_blockers": translation_blockers,
                "recoverable_execution_blockers": recoverable,
                "hard_execution_blockers": hard,
                "price_instruction": dict(instruction),
                "midpoint_max_loss_per_contract_dollars": midpoint_max_loss,
                "initial_limit_max_loss_per_contract_dollars": actual_max_loss,
                "strategy_position_size_multiplier": multiplier,
                "strategy_adjusted_risk_budget_dollars": adjusted_budget,
                "risk_based_contract_quantity": risk_quantity,
                "contract_quantity": final_quantity,
                "minimum_leg_volume": minimum_volume,
                "minimum_leg_open_interest": minimum_oi,
                "capacity_diagnostics": capacity_diagnostics,
                "execution_pnl_per_contract_dollars": pnl_per_contract,
                "execution_pnl_diagnostics": pnl_diagnostics,
            }
        )
        rows.append(row)

    sized_rows = [row for row in rows if row["sizing_state"] == "sized"]
    skipped_rows = [row for row in rows if row["sizing_state"] == "skipped"]
    pnls = [float(row["realized_pnl_dollars"]) for row in sized_rows]
    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value < 0]

    summary = {
        "adapter_type": "exact_sequential_execution_capacity_replay_builder",
        "artifact_type": "signalforge_exact_sequential_execution_capacity_replay",
        "contract": "exact_sequential_execution_capacity_replay",
        "is_ready": bool(sized_rows) and current_equity > 0,
        "blocker_count": 0 if sized_rows and current_equity > 0 else 1,
        "blockers": (
            []
            if sized_rows and current_equity > 0
            else ["no_sized_trades_or_non_positive_ending_equity"]
        ),
        "execution_policy": policy_name,
        "capacity_policy": dict(policy),
        "entry_fill_policy": "configured_initial_limit",
        "input_trade_template_count": len(templates),
        "sized_trade_count": len(sized_rows),
        "skipped_sequence_row_count": len(skipped_rows),
        "sizing_skip_reason_counts": dict(sorted(skip_counts.items())),
        "execution_blocker_counts": dict(sorted(blocker_counts.items())),
        "capacity_state_counts": dict(sorted(capacity_state_counts.items())),
        "pnl_theoretical_bound_adjustment_count": pnl_bound_count,
        "capital_model": {
            "starting_equity": starting_equity,
            "ending_equity": current_equity,
            "risk_per_trade_pct": risk_per_trade_pct,
            "max_trade_risk_dollars": max_trade_risk_dollars,
            "min_realized_return": min_realized_return,
            "max_realized_return": scenario_max_return,
            "compounding": True,
            "risk_sequence": (
                "current equity -> target risk -> strategy multiplier -> "
                "initial-limit max loss -> whole-contract risk quantity -> "
                "capacity quantity"
            ),
            "pnl_sequence": (
                "historical midpoint pnl per contract -> initial-limit entry "
                "concession -> theoretical pnl bounds -> realized portfolio pnl"
            ),
        },
        "performance_preview": {
            "total_pnl_dollars": sum(pnls),
            "ending_equity": current_equity,
            "total_return_pct": (
                (current_equity - starting_equity) / starting_equity
                if starting_equity > 0
                else None
            ),
            "winning_trade_count": len(wins),
            "losing_trade_count": len(losses),
            "win_rate": len(wins) / len(sized_rows) if sized_rows else None,
            "gross_profit_dollars": sum(wins),
            "gross_loss_dollars": abs(sum(losses)),
            "profit_factor": (
                sum(wins) / abs(sum(losses)) if losses else None
            ),
        },
        "breakdowns": {
            "strategy_pnl_dollars": dict(
                sorted(strategy_pnl.items(), key=lambda item: -item[1])
            )
        },
        "explicit_exclusions": [
            "commissions_and_fees",
            "intraday_market_impact_model",
            "partial_fill_timing",
            "complex_order_book_history",
            "open_position_overlap_modeling",
            "portfolio_margin",
        ],
    }
    return rows, summary


def locate_original_equity_summary(
    canonical_root: Path,
    scenario: int,
) -> Path | None:
    branch = f"max_return_{scenario}"
    for stage_name in (
        "25A_equity_reconstruction_return_bound_sensitivity",
        "25_equity_reconstruction_return_bound_sensitivity",
    ):
        root = canonical_root / stage_name / branch
        matches = sorted(
            root.rglob(
                "signalforge_portfolio_equity_reconstruction_summary.json"
            )
        ) if root.exists() else []
        if matches:
            return matches[0]
    return None


def compact_metrics(report: Mapping[str, Any]) -> dict[str, Any]:
    overview = report.get("overview")
    risk_metrics = report.get("risk_metrics")
    trade_metrics = report.get("trade_metrics")
    daily_metrics = report.get("daily_metrics")

    overview = overview if isinstance(overview, Mapping) else {}
    risk_metrics = risk_metrics if isinstance(risk_metrics, Mapping) else {}
    trade_metrics = trade_metrics if isinstance(trade_metrics, Mapping) else {}
    daily_metrics = daily_metrics if isinstance(daily_metrics, Mapping) else {}

    return {
        "is_ready": report.get("is_ready"),
        "ending_equity": overview.get("ending_equity"),
        "total_return_pct": overview.get("total_return_pct"),
        "cagr": overview.get("cagr"),
        "max_drawdown_pct": risk_metrics.get("max_drawdown_pct"),
        "trade_count": trade_metrics.get("trade_count"),
        "win_rate": trade_metrics.get("win_rate"),
        "profit_factor": trade_metrics.get("profit_factor"),
        "annualized_sharpe": daily_metrics.get("annualized_sharpe"),
        "annualized_sortino": daily_metrics.get("annualized_sortino"),
    }


def load_project_engines():
    from signalforge.engines.execution import translation_rulebook as translation
    from signalforge.engines.portfolio_construction import position_sizing
    from signalforge.backtesting import portfolio_equity_reconstruction as equity
    from signalforge.backtesting import portfolio_metrics_report as metrics

    return translation, equity, metrics, position_sizing

def run(args: argparse.Namespace) -> dict[str, Any]:
    repo_root = args.repo_root.resolve()
    canonical_root = resolve_repo_path(repo_root, args.canonical_root)
    config_path = require_file(
        resolve_repo_path(repo_root, args.config),
        "daily-core config",
    )
    output_root = resolve_repo_path(repo_root, args.output_root)
    run_dir = (
        resolve_repo_path(repo_root, args.run_dir)
        if args.run_dir is not None
        else output_root / utc_stamp()
    )

    if run_dir.exists() and any(run_dir.iterdir()):
        raise RuntimeError(
            f"Output directory already exists and is not empty: {run_dir}"
        )
    run_dir.mkdir(parents=True, exist_ok=True)

    _, equity, metrics, position_sizing = load_project_engines()

    config = read_json(config_path)
    input_paths = config.get("input_paths")
    if not isinstance(input_paths, Mapping):
        raise RuntimeError(f"input_paths missing from {config_path}")

    base_map_value = input_paths.get("base_strategy_map")
    if not base_map_value:
        raise RuntimeError(f"base_strategy_map missing from {config_path}")

    base_map_path = require_file(
        resolve_repo_path(repo_root, str(base_map_value)),
        "base strategy execution map",
    )

    stage10 = canonical_root / "10_resolved_execution_rules_v21"
    resolved_rows_path = require_file(
        stage10
        / "signalforge_resolved_strategy_execution_rules_v21.jsonl",
        "canonical resolved execution-rule rows",
    )

    stage23 = canonical_root / "23_selected_trade_sequence_pruned"

    selected_rows_path = require_file(
        stage23
        / "signalforge_portfolio_selected_trade_sequence.jsonl",
        "canonical selected-trade-sequence rows",
    )

    selected_summary_path = require_file(
        stage23
        / "signalforge_portfolio_selected_trade_sequence_summary.json",
        "canonical selected-trade-sequence summary",
    )

    selected_summary = read_json(selected_summary_path)

    if selected_summary.get("is_ready") is not True:
        raise RuntimeError(
            "Canonical selected-trade-sequence summary is not ready."
        )

    stage24 = canonical_root / "24_position_sizing_return_bound_sensitivity"

    manifest_path = require_file(
        stage24 / "stage24_promotion_manifest.json",
        "stage-24 promotion manifest",
    )

    manifest = read_json(manifest_path)

    starting_equity = float(
        manifest.get("starting_equity", 100000.0)
    )
    risk_per_trade_pct = float(
        manifest.get("risk_per_trade_pct", 0.01)
    )
    max_trade_risk_dollars = float(
        manifest.get("max_trade_risk_dollars", 1000.0)
    )
    min_realized_return = float(
        manifest.get("min_realized_return", -1.0)
    )

    policies = {
        name: CAPACITY_POLICIES[name]
        for name in args.policies
    }

    scenarios = sorted(set(args.scenarios))

    matrix: dict[str, dict[str, Any]] = {}
    all_ready = True

    print("\n--- execution-aware historical core inputs ---")
    print("selected rows:", selected_rows_path)
    print("selected summary:", selected_summary_path)
    print("base strategy map:", base_map_path)
    print("resolved execution rules:", resolved_rows_path)
    print("starting equity:", starting_equity)
    print("risk per trade:", risk_per_trade_pct)
    print("maximum trade risk:", max_trade_risk_dollars)
    print("minimum realized return:", min_realized_return)

    for scenario in scenarios:
        scenario_name = f"max_return_{scenario}"
        matrix[scenario_name] = {}

        original_summary_path = locate_original_equity_summary(
            canonical_root,
            scenario,
        )

        original_summary = (
            read_json(original_summary_path)
            if original_summary_path is not None
            else {}
        )

        for policy_name, policy in policies.items():
            replay_dir = run_dir / scenario_name / policy_name
            sizing_dir = replay_dir / "position_sizing"
            equity_dir = replay_dir / "equity"
            metrics_dir = replay_dir / "metrics"

            sizing_result = position_sizing.build_from_paths(
                selected_trade_sequence_rows_path=selected_rows_path,
                selected_trade_sequence_summary_path=selected_summary_path,
                output_dir=sizing_dir,
                starting_equity=starting_equity,
                risk_per_trade_pct=risk_per_trade_pct,
                max_trade_risk_dollars=max_trade_risk_dollars,
                min_realized_return=min_realized_return,
                max_realized_return=float(scenario),
                mode=position_sizing.HISTORICAL_REPLAY_MODE,
                execution_aware_historical_replay=True,
                base_strategy_map_path=base_map_path,
                resolved_execution_rule_rows_path=resolved_rows_path,
                execution_capacity_policy=policy_name,
            )

            rows = list(sizing_result.rows)
            summary = dict(sizing_result.summary)

            summary_paths = summary.get("paths")
            if not isinstance(summary_paths, Mapping):
                summary_paths = {}

            rows_path = summary_paths.get("rows_path")
            summary_path = summary_paths.get("summary_path")

            equity_result = equity.build_portfolio_equity_reconstruction(
                position_sizing_rows=rows,
                position_sizing_summary=summary,
                output_dir=equity_dir,
            )

            metrics_result = metrics.build_portfolio_metrics_report(
                equity_curve_rows=equity_result.rows,
                equity_reconstruction_summary=equity_result.summary,
                position_sizing_rows=rows,
                position_sizing_summary=summary,
                output_dir=metrics_dir,
            )

            ready = all(
                (
                    summary.get("is_ready") is True,
                    equity_result.summary.get("is_ready") is True,
                    metrics_result.report.get("is_ready") is True,
                )
            )

            all_ready = all_ready and ready

            capital_model = summary.get("capital_model")
            if not isinstance(capital_model, Mapping):
                capital_model = {}

            core_ending_equity = as_float(
                capital_model.get("ending_equity")
            )

            if core_ending_equity is None:
                performance_preview = summary.get(
                    "performance_preview"
                )
                if isinstance(performance_preview, Mapping):
                    core_ending_equity = as_float(
                        performance_preview.get("ending_equity")
                    )

            result = {
                "is_ready": ready,
                "scenario": scenario_name,
                "policy": policy_name,
                "position_sizing_owner": (
                    "signalforge.engines.portfolio_construction."
                    "position_sizing.build_from_paths"
                ),
                "execution_aware_historical_replay": True,
                "original_canonical_equity_summary_path": (
                    str(original_summary_path)
                    if original_summary_path is not None
                    else None
                ),
                "original_canonical_ending_equity": (
                    original_summary.get("ending_equity")
                ),
                "sizing_rows_path": (
                    str(rows_path)
                    if rows_path is not None
                    else None
                ),
                "sizing_summary_path": (
                    str(summary_path)
                    if summary_path is not None
                    else None
                ),
                "equity_summary_path": str(
                    equity_result.summary.get("paths", {}).get(
                        "summary_path"
                    )
                ),
                "metrics_report_path": str(
                    metrics_result.report.get("paths", {}).get(
                        "report_path"
                    )
                ),
                "input_trade_count": len(rows),
                "sized_trade_count": summary.get(
                    "sized_trade_count"
                ),
                "skipped_trade_count": summary.get(
                    "skipped_sequence_row_count"
                ),
                "recovered_trade_count": summary.get(
                    "execution_capacity_recovered_trade_count"
                ),
                "core_ending_equity": core_ending_equity,
                "ending_equity": equity_result.summary.get(
                    "ending_equity"
                ),
                "total_return_pct": equity_result.summary.get(
                    "total_return_pct"
                ),
                "max_drawdown_pct": equity_result.summary.get(
                    "max_drawdown_pct"
                ),
                "metrics": compact_metrics(metrics_result.report),
            }

            matrix[scenario_name][policy_name] = result

    decomposition: dict[str, Any] = {}

    for scenario_name, scenario_matrix in matrix.items():
        decomposition[scenario_name] = {}

        strict_binary_result = scenario_matrix.get("strict_binary")
        if not isinstance(strict_binary_result, Mapping):
            continue

        strict_binary_equity = as_float(
            strict_binary_result.get("ending_equity")
        )
        if strict_binary_equity is None:
            continue

        for family in (
            "conservative",
            "balanced",
            "permissive",
        ):
            control_name = f"strict_{family}"
            control_result = scenario_matrix.get(control_name)
            recovery_result = scenario_matrix.get(family)

            if (
                not isinstance(control_result, Mapping)
                or not isinstance(recovery_result, Mapping)
            ):
                continue

            control_equity = as_float(
                control_result.get("ending_equity")
            )
            recovery_equity = as_float(
                recovery_result.get("ending_equity")
            )

            if (
                control_equity is None
                or recovery_equity is None
            ):
                continue

            decomposition[scenario_name][family] = {
                "strict_binary_equity": strict_binary_equity,
                "strict_capacity_control_equity": control_equity,
                "full_recovery_policy_equity": recovery_equity,
                "capacity_haircut_on_strict_clean_trades": (
                    strict_binary_equity - control_equity
                ),
                "incremental_recovery_uplift": (
                    recovery_equity - control_equity
                ),
                "net_policy_difference_vs_strict_binary": (
                    recovery_equity - strict_binary_equity
                ),
            }

    overall = {
        "artifact_type": (
            "signalforge_execution_aware_historical_replay_matrix"
        ),
        "schema_version": (
            "signalforge_execution_aware_historical_replay_matrix.v2"
        ),
        "created_at_utc": utc_now(),
        "is_ready": all_ready,
        "state": (
            "execution_aware_historical_core_replays_ready_for_review"
            if all_ready
            else "execution_aware_historical_core_replays_not_ready"
        ),
        "promotion_performed": False,
        "repo_root": str(repo_root),
        "canonical_root": str(canonical_root),
        "run_dir": str(run_dir),
        "inputs": {
            "config_path": str(config_path),
            "base_strategy_map_path": str(base_map_path),
            "resolved_execution_rules_path": str(resolved_rows_path),
            "selected_trade_sequence_rows_path": str(
                selected_rows_path
            ),
            "selected_trade_sequence_summary_path": str(
                selected_summary_path
            ),
            "stage24_manifest_path": str(manifest_path),
            "starting_equity": starting_equity,
            "risk_per_trade_pct": risk_per_trade_pct,
            "max_trade_risk_dollars": max_trade_risk_dollars,
            "min_realized_return": min_realized_return,
        },
        "policies": policies,
        "scenarios": scenarios,
        "matrix": matrix,
        "decomposition": decomposition,
        "method": {
            "position_sizing_owner": (
                "signalforge.engines.portfolio_construction."
                "position_sizing.build_from_paths"
            ),
            "execution_aware_historical_replay": True,
            "entry_fill": "configured initial limit",
            "risk_recalculation_at_entry_fill": True,
            "whole_contract_rounding": True,
            "hard_blockers_rejected": True,
            "sequential_compounding": True,
            "equity_and_metrics_rebuilt": True,
        },
        "next_action": (
            "Review the core-owned replay matrix before any "
            "promotion decision."
        ),
    }

    summary_path = (
        run_dir
        / "signalforge_exact_execution_capacity_replay_matrix_summary.json"
    )

    overall["summary_path"] = str(summary_path)
    write_json(summary_path, overall)

    latest_path = (
        output_root
        / "latest_exact_execution_capacity_replays.json"
    )

    write_json(
        latest_path,
        {
            "is_ready": all_ready,
            "state": overall["state"],
            "run_dir": str(run_dir),
            "summary_path": str(summary_path),
            "position_sizing_owner": overall["method"][
                "position_sizing_owner"
            ],
            "execution_aware_historical_replay": True,
        },
    )

    print("\n=== Execution-aware historical core replays ===")
    print(
        "scenario       policy          trades   recovered   "
        "ending equity   total return   max DD       Sharpe      Sortino"
    )

    for scenario_name in matrix:
        for policy_name in policies:
            result = matrix[scenario_name][policy_name]
            metrics_compact = result["metrics"]

            ending = result.get("ending_equity")
            total_return = result.get("total_return_pct")
            max_dd = result.get("max_drawdown_pct")
            sharpe = metrics_compact.get("annualized_sharpe")
            sortino = metrics_compact.get("annualized_sortino")

            def fmt_money(value: Any) -> str:
                return (
                    f"{float(value):,.2f}"
                    if value is not None
                    else "n/a"
                )

            def fmt_pct(value: Any) -> str:
                return (
                    f"{float(value):.2%}"
                    if value is not None
                    else "n/a"
                )

            def fmt_ratio(value: Any) -> str:
                return (
                    f"{float(value):.3f}"
                    if value is not None
                    else "n/a"
                )

            print(
                f"{scenario_name:14} "
                f"{policy_name:15} "
                f"{str(result.get('sized_trade_count')):>6} "
                f"{str(result.get('recovered_trade_count')):>9} "
                f"${fmt_money(ending):>14} "
                f"{fmt_pct(total_return):>12} "
                f"{fmt_pct(max_dd):>10} "
                f"{fmt_ratio(sharpe):>11} "
                f"{fmt_ratio(sortino):>11}"
            )

    print("\nstate:", overall["state"])
    print("is_ready:", overall["is_ready"])
    print(
        "position_sizing_owner:",
        overall["method"]["position_sizing_owner"],
    )
    print("execution_aware_historical_replay: True")
    print("promotion_performed: False")
    print("summary:", summary_path)

    return overall

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run exact sequential historical execution-capacity replays "
            "with initial-limit pricing, risk recomputation, capacity caps, "
            "compounding, equity reconstruction, and portfolio metrics."
        )
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path.cwd(),
    )
    parser.add_argument(
        "--canonical-root",
        type=Path,
        default=DEFAULT_CANONICAL_ROOT,
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=DEFAULT_OUTPUT_ROOT,
    )
    parser.add_argument(
        "--run-dir",
        type=Path,
        default=None,
    )
    parser.add_argument(
        "--scenarios",
        type=int,
        nargs="+",
        default=list(DEFAULT_SCENARIOS),
    )
    parser.add_argument(
        "--policies",
        nargs="+",
        choices=tuple(CAPACITY_POLICIES),
        default=list(CAPACITY_POLICIES),
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    report = run(args)
    return 0 if report.get("is_ready") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
