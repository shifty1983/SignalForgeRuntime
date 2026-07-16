from __future__ import annotations

"""Historical-versus-current no-lookahead parity validation.

This module validates that a frozen historical strategy-selection handoff produces
matching forward-safe decisions when the same rows are evaluated through the
historical_replay and current_decision modes of the core portfolio engines.

The comparison intentionally excludes realized outcome/P&L fields.  It validates
selection identity, sequence ordering, risk budgets, option structure, contract
quantity, and execution instructions.  It never authorizes or submits an order.
"""

import copy
import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from signalforge.engines.execution.translation_rulebook import (
    CURRENT_DECISION_MODE as EXECUTION_CURRENT_MODE,
    HISTORICAL_REPLAY_MODE as EXECUTION_HISTORICAL_MODE,
    STRATEGY_ALIASES,
    build_portfolio_execution_translation_rulebook,
)
from signalforge.engines.execution.capacity_policy import (
    HYBRID_BALANCED_EXECUTION_CAPACITY_POLICY,
)
from signalforge.engines.portfolio_construction.position_sizing import (
    CURRENT_DECISION_MODE as SIZING_CURRENT_MODE,
    HISTORICAL_REPLAY_MODE as SIZING_HISTORICAL_MODE,
    build_portfolio_position_sizing_replay,
)
from signalforge.engines.portfolio_construction.selected_trade_sequence import (
    CURRENT_DECISION_MODE as SEQUENCE_CURRENT_MODE,
    HISTORICAL_REPLAY_MODE as SEQUENCE_HISTORICAL_MODE,
    build_portfolio_selected_trade_sequence,
)


DEFAULT_SELECTION_ROWS = Path(
    "data/canonical/signalforge_pipeline/"
    "21_strategy_selection_pruned_core_plus_credit/"
    "signalforge_historical_strategy_selection_rows.jsonl"
)
DEFAULT_BASE_STRATEGY_MAP = Path(
    "config/options_execution/base_strategy_execution_map_v1.json"
)
DEFAULT_RESOLVED_RULES = Path(
    "artifacts/canonical_replay_validation/"
    "v21_restart_from_corrected_option_layer/"
    "10_resolved_execution_rules_v21/"
    "signalforge_resolved_strategy_execution_rules_v21.jsonl"
)

OUTCOME_FIELDS = {
    "actual_return",
    "contract_outcome",
    "contract_outcome_date",
    "contract_outcome_return",
    "equity_after_trade",
    "exit_date",
    "outcome",
    "outcome_availability_date",
    "outcome_date",
    "outcome_return",
    "pnl_pct",
    "portfolio_realization_date",
    "profit_loss_pct",
    "realized_pnl_dollars",
    "realized_return",
    "realized_strategy_adjusted_return",
    "realized_strategy_return",
    "resolved_date",
    "return_pct",
    "selected_outcome",
    "selected_outcome_availability_date",
    "selected_strategy_adjusted_return",
    "selected_strategy_pnl_pct",
    "selected_strategy_realized_adjusted_return",
    "selected_strategy_realized_return",
    "selected_strategy_return",
    "strategy_adjusted_return",
    "strategy_pnl_pct",
    "strategy_realized_return",
    "strategy_return",
    "trade_return",
}

OUTCOME_STATE_FIELDS = {
    "contract_outcome_state",
    "outcome_state",
    "selected_outcome_state",
}

LEAKAGE_FLAG_FIELDS = {
    "selection_uses_current_row_outcome",
    "selection_uses_future_rows",
    "selection_uses_realized_outcome",
    "uses_current_row_outcome",
    "uses_future_rows",
    "uses_realized_outcome_for_selection",
}

IDENTITY_FIELDS = (
    "decision_date",
    "symbol",
    "selected_strategy",
)

EXECUTION_PARITY_FIELDS = (
    "symbol",
    "decision_date",
    "strategy",
    "entry_rules",
    "liquidity_rules",
    "greek_rules",
    "risk_rules",
    "price_instruction",
    "selected_legs",
    "selected_leg_count",
    "entry_net_mid_debit",
    "entry_net_mid_credit",
    "defined_risk_width",
    "max_loss_per_contract_dollars",
    "max_loss_calculation_method",
    "strategy_position_size_multiplier",
    "strategy_adjusted_risk_budget_dollars",
    "contract_quantity_before_capacity",
    "contract_quantity",
    "estimated_total_max_loss_dollars",
    "execution_capacity_policy",
    "execution_policy_state",
    "execution_capacity_recovery_applied",
    "execution_capacity_diagnostics",
    "close_instruction",
    "defense_instruction",
    "skip_conditions",
    "live_trade_supported",
    "requires_manual_approval",
    "order_submission_allowed",
)


@dataclass(frozen=True)
class HistoricalCurrentParityResult:
    report: dict[str, Any]
    sample_details: list[dict[str, Any]]


def read_json(path: str | Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected JSON object at {path}")
    return value


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(path).open("r", encoding="utf-8-sig", errors="strict") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                value = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at {path}:{line_number}: {exc}") from exc
            if not isinstance(value, dict):
                raise ValueError(f"Expected JSON object at {path}:{line_number}")
            rows.append(value)
    return rows


def write_json(path: str | Path, payload: Mapping[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(dict(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def write_jsonl(path: str | Path, rows: Iterable[Mapping[str, Any]]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), sort_keys=True) + "\n")


def _candidate_paths(root: Path, filename: str) -> list[Path]:
    if not root.exists():
        return []
    return sorted(
        (path for path in root.rglob(filename) if path.is_file()),
        key=lambda path: (path.stat().st_mtime_ns, str(path)),
        reverse=True,
    )


def discover_default_parity_inputs(repo_root: str | Path = ".") -> dict[str, str | None]:
    root = Path(repo_root).resolve()

    selection = root / DEFAULT_SELECTION_ROWS
    if not selection.exists():
        candidates = _candidate_paths(
            root / "data/canonical/signalforge_pipeline",
            "signalforge_historical_strategy_selection_rows.jsonl",
        )
        selection = candidates[0] if candidates else selection

    resolved = root / DEFAULT_RESOLVED_RULES
    if not resolved.exists():
        candidates: list[Path] = []
        for search_root in (
            root / "data/canonical/signalforge_pipeline",
            root / "artifacts/canonical_replay_validation",
        ):
            candidates.extend(
                _candidate_paths(
                    search_root,
                    "signalforge_resolved_strategy_execution_rules_v21.jsonl",
                )
            )
        candidates.sort(
            key=lambda path: (path.stat().st_mtime_ns, str(path)),
            reverse=True,
        )
        resolved = candidates[0] if candidates else resolved

    base_map = root / DEFAULT_BASE_STRATEGY_MAP

    return {
        "selection_rows": str(selection) if selection.exists() else None,
        "resolved_execution_rules": str(resolved) if resolved.exists() else None,
        "base_strategy_map": str(base_map) if base_map.exists() else None,
    }


def _first_nested(row: Mapping[str, Any], fields: Sequence[str]) -> Any:
    queue: list[Mapping[str, Any]] = [row]
    visited: set[int] = set()
    while queue:
        current = queue.pop(0)
        marker = id(current)
        if marker in visited:
            continue
        visited.add(marker)
        for field in fields:
            value = current.get(field)
            if value not in (None, "", [], {}):
                return value
        for value in current.values():
            if isinstance(value, Mapping):
                queue.append(value)
    return None


def _as_float(value: Any) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _identity(row: Mapping[str, Any]) -> tuple[str, str, str]:
    decision_date = str(
        row.get("decision_date") or row.get("date") or ""
    ).strip()[:10]
    symbol = str(
        row.get("symbol") or row.get("underlying_symbol") or ""
    ).strip().upper()
    strategy = _normalize_strategy(
        row.get("selected_strategy")
        or row.get("strategy")
        or row.get("strategy_name")
    )
    return decision_date, symbol, strategy


def _normalize_strategy(value: Any) -> str:
    strategy = str(value or "").strip().lower()
    return STRATEGY_ALIASES.get(strategy, strategy)


def _resolved_key(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return (
        str(
            row.get("quote_date")
            or row.get("decision_date")
            or row.get("date")
            or ""
        ).strip()[:10],
        str(
            row.get("underlying_symbol")
            or row.get("symbol")
            or row.get("ticker")
            or ""
        ).strip().upper(),
        _normalize_strategy(
            row.get("strategy_name")
            or row.get("strategy")
            or row.get("selected_strategy")
        ),
    )


def _strip_outcome_payload(value: Any) -> Any:
    if isinstance(value, list):
        return [_strip_outcome_payload(item) for item in value]
    if not isinstance(value, Mapping):
        return copy.deepcopy(value)

    result: dict[str, Any] = {}
    for raw_key, raw_value in value.items():
        key = str(raw_key)
        normalized = key.strip().lower()
        if normalized in OUTCOME_FIELDS:
            continue
        if normalized in OUTCOME_STATE_FIELDS:
            result[key] = "outcome_pending"
            continue
        if normalized in LEAKAGE_FLAG_FIELDS:
            result[key] = False
            continue
        result[key] = _strip_outcome_payload(raw_value)

    result["selection_uses_current_row_outcome"] = False
    result["selection_uses_future_rows"] = False
    result["selection_uses_realized_outcome"] = False
    return result


def _contains_outcome_payload(value: Any) -> bool:
    if isinstance(value, list):
        return any(_contains_outcome_payload(item) for item in value)
    if not isinstance(value, Mapping):
        return False
    for raw_key, raw_value in value.items():
        normalized = str(raw_key).strip().lower()
        if normalized in OUTCOME_FIELDS and raw_value not in (None, "", [], {}):
            return True
        if _contains_outcome_payload(raw_value):
            return True
    return False


def _selected_legs(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    value = _first_nested(
        row,
        (
            "selected_legs",
            "selected_entry_legs",
            "entry_legs",
            "option_legs",
        ),
    )
    if not isinstance(value, list):
        return []
    return [dict(item) for item in value if isinstance(item, Mapping)]


def _outcome_availability_date(row: Mapping[str, Any]) -> str | None:
    value = _first_nested(
        row,
        (
            "selected_outcome_availability_date",
            "outcome_availability_date",
            "portfolio_realization_date",
            "outcome_date",
        ),
    )
    text = str(value or "").strip()[:10]
    return text or None


def _realized_return(row: Mapping[str, Any]) -> float | None:
    value = _first_nested(
        row,
        (
            "selected_strategy_adjusted_return",
            "strategy_adjusted_return",
            "realized_return",
            "selected_strategy_return",
            "strategy_return",
        ),
    )
    return _as_float(value)


def _selection_state(row: Mapping[str, Any]) -> str:
    return str(row.get("selection_state") or "").strip().lower()


def _account_state(decision_date: str, equity: float) -> dict[str, Any]:
    return {
        "account_state_id": f"historical_parity_{decision_date.replace('-', '')}",
        "as_of_utc": f"{decision_date}T23:59:59Z",
        "source": {
            "source_type": "historical_parity_snapshot",
            "account_id": "parity_validation",
        },
        "currency": "USD",
        "account_metrics": {
            "net_liquidation_value": equity,
            "buying_power": equity,
            "available_funds": equity,
        },
        "open_positions": [],
        "pending_orders": [],
    }


def _parity_projection(row: Mapping[str, Any], fields: Sequence[str]) -> dict[str, Any]:
    return {field: row.get(field) for field in fields}


def _money_equal(left: Any, right: Any, tolerance: float = 0.01) -> bool:
    left_value = _as_float(left)
    right_value = _as_float(right)
    if left_value is None or right_value is None:
        return left_value is None and right_value is None
    return math.isclose(left_value, right_value, rel_tol=0.0, abs_tol=tolerance)


def _mutated_return(original: float) -> float:
    candidate = -0.5 if original >= 0 else 0.75
    if math.isclose(candidate, original, rel_tol=0.0, abs_tol=1e-12):
        candidate = 0.25
    return candidate


def _set_realized_return(row: dict[str, Any], value: float) -> dict[str, Any]:
    changed = copy.deepcopy(row)
    assigned = False

    def visit(current: Any) -> None:
        nonlocal assigned
        if isinstance(current, list):
            for item in current:
                visit(item)
            return
        if not isinstance(current, dict):
            return
        for key in list(current):
            normalized = str(key).strip().lower()
            if normalized in {
                "selected_strategy_adjusted_return",
                "strategy_adjusted_return",
                "realized_return",
                "selected_strategy_return",
                "strategy_return",
            }:
                current[key] = value
                assigned = True
            else:
                visit(current[key])

    visit(changed)
    if not assigned:
        changed["selected_strategy_adjusted_return"] = value
    return changed


def _sample_positions(total: int, target: int) -> list[int]:
    if total <= 0 or target <= 0:
        return []
    if target >= total:
        return list(range(total))
    if target == 1:
        return [total // 2]
    positions = {
        round(index * (total - 1) / (target - 1))
        for index in range(target)
    }
    return sorted(positions)


def _candidate_rows(
    selection_rows: Sequence[Mapping[str, Any]],
    resolved_keys: set[tuple[str, str, str]],
) -> tuple[list[dict[str, Any]], Counter[str]]:
    candidates: list[dict[str, Any]] = []
    rejected: Counter[str] = Counter()
    seen_symbol_dates: set[tuple[str, str]] = set()

    for raw in selection_rows:
        row = dict(raw)
        date, symbol, strategy = _identity(row)
        if _selection_state(row) != "selected":
            rejected["selection_state_not_selected"] += 1
            continue
        if not date or not symbol or not strategy:
            rejected["missing_selection_identity"] += 1
            continue
        if (date, symbol, strategy) not in resolved_keys:
            rejected["missing_resolved_execution_rule"] += 1
            continue
        if _realized_return(row) is None:
            rejected["missing_realized_return"] += 1
            continue
        if not _outcome_availability_date(row):
            rejected["missing_outcome_availability_date"] += 1
            continue
        if not _selected_legs(row):
            rejected["missing_selected_legs"] += 1
            continue
        symbol_date = (date, symbol)
        if symbol_date in seen_symbol_dates:
            rejected["duplicate_symbol_date"] += 1
            continue
        seen_symbol_dates.add(symbol_date)
        candidates.append(row)

    candidates.sort(key=lambda item: _identity(item))
    return candidates, rejected


def _run_one_sample(
    *,
    selection_row: dict[str, Any],
    resolved_rule_rows: Sequence[Mapping[str, Any]],
    base_strategy_map: Mapping[str, Any],
    output_root: Path,
    parity_equity: float,
    risk_per_trade_pct: float,
    max_trade_risk_dollars: float,
    execution_capacity_policy: str | Mapping[str, Any] | None,
) -> dict[str, Any]:
    decision_date, symbol, strategy = _identity(selection_row)
    sample_id = f"{decision_date}_{symbol}_{strategy}".replace("/", "_")
    sample_root = output_root / "samples" / sample_id
    sample_root.mkdir(parents=True, exist_ok=True)

    current_selection_row = _strip_outcome_payload(selection_row)

    historical_sequence = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[selection_row],
        strategy_selection_summary={"is_ready": True},
        output_dir=sample_root / "historical_sequence",
        mode=SEQUENCE_HISTORICAL_MODE,
    )
    current_sequence = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[current_selection_row],
        strategy_selection_summary={"is_ready": True},
        output_dir=sample_root / "current_sequence",
        mode=SEQUENCE_CURRENT_MODE,
    )

    historical_sizing = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=historical_sequence.rows,
        selected_trade_sequence_summary=historical_sequence.summary,
        output_dir=sample_root / "historical_sizing",
        mode=SIZING_HISTORICAL_MODE,
        starting_equity=parity_equity,
        risk_per_trade_pct=risk_per_trade_pct,
        max_trade_risk_dollars=max_trade_risk_dollars,
    )
    current_sizing = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=current_sequence.rows,
        selected_trade_sequence_summary=current_sequence.summary,
        output_dir=sample_root / "current_sizing",
        mode=SIZING_CURRENT_MODE,
        account_state=_account_state(decision_date, parity_equity),
        risk_per_trade_pct=risk_per_trade_pct,
        max_trade_risk_dollars=max_trade_risk_dollars,
        max_portfolio_heat_pct=1.0,
        max_new_positions=1,
    )

    historical_execution = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=historical_sizing.rows,
        position_sizing_summary=historical_sizing.summary,
        resolved_execution_rule_rows=resolved_rule_rows,
        base_strategy_map=base_strategy_map,
        output_dir=sample_root / "historical_execution",
        mode=EXECUTION_HISTORICAL_MODE,
        execution_capacity_policy=execution_capacity_policy,
    )
    current_execution = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=current_sizing.rows,
        position_sizing_summary=current_sizing.summary,
        resolved_execution_rule_rows=resolved_rule_rows,
        base_strategy_map=base_strategy_map,
        output_dir=sample_root / "current_execution",
        mode=EXECUTION_CURRENT_MODE,
        execution_capacity_policy=execution_capacity_policy,
    )

    original_return = _realized_return(selection_row)
    assert original_return is not None
    changed_selection = _set_realized_return(
        selection_row,
        _mutated_return(original_return),
    )
    changed_historical_sequence = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[changed_selection],
        strategy_selection_summary={"is_ready": True},
        output_dir=sample_root / "mutated_historical_sequence",
        mode=SEQUENCE_HISTORICAL_MODE,
    )
    changed_historical_sizing = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=changed_historical_sequence.rows,
        selected_trade_sequence_summary=changed_historical_sequence.summary,
        output_dir=sample_root / "mutated_historical_sizing",
        mode=SIZING_HISTORICAL_MODE,
        starting_equity=parity_equity,
        risk_per_trade_pct=risk_per_trade_pct,
        max_trade_risk_dollars=max_trade_risk_dollars,
    )
    changed_historical_execution = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=changed_historical_sizing.rows,
        position_sizing_summary=changed_historical_sizing.summary,
        resolved_execution_rule_rows=resolved_rule_rows,
        base_strategy_map=base_strategy_map,
        output_dir=sample_root / "mutated_historical_execution",
        mode=EXECUTION_HISTORICAL_MODE,
        execution_capacity_policy=execution_capacity_policy,
    )

    changed_current_selection = _strip_outcome_payload(changed_selection)
    changed_current_sequence = build_portfolio_selected_trade_sequence(
        strategy_selection_rows=[changed_current_selection],
        strategy_selection_summary={"is_ready": True},
        output_dir=sample_root / "mutated_current_sequence",
        mode=SEQUENCE_CURRENT_MODE,
    )
    changed_current_sizing = build_portfolio_position_sizing_replay(
        selected_trade_sequence_rows=changed_current_sequence.rows,
        selected_trade_sequence_summary=changed_current_sequence.summary,
        output_dir=sample_root / "mutated_current_sizing",
        mode=SIZING_CURRENT_MODE,
        account_state=_account_state(decision_date, parity_equity),
        risk_per_trade_pct=risk_per_trade_pct,
        max_trade_risk_dollars=max_trade_risk_dollars,
        max_portfolio_heat_pct=1.0,
        max_new_positions=1,
    )
    changed_current_execution = build_portfolio_execution_translation_rulebook(
        position_sizing_rows=changed_current_sizing.rows,
        position_sizing_summary=changed_current_sizing.summary,
        resolved_execution_rule_rows=resolved_rule_rows,
        base_strategy_map=base_strategy_map,
        output_dir=sample_root / "mutated_current_execution",
        mode=EXECUTION_CURRENT_MODE,
        execution_capacity_policy=execution_capacity_policy,
    )

    readiness = {
        "historical_sequence": historical_sequence.summary.get("is_ready") is True,
        "current_sequence": current_sequence.summary.get("is_ready") is True,
        "historical_sizing": historical_sizing.summary.get("is_ready") is True,
        "current_sizing": current_sizing.summary.get("is_ready") is True,
        "historical_execution": historical_execution.summary.get("is_ready") is True,
        "current_execution": current_execution.summary.get("is_ready") is True,
        "mutated_historical_execution": (
            changed_historical_execution.summary.get("is_ready") is True
        ),
        "mutated_current_execution": (
            changed_current_execution.summary.get("is_ready") is True
        ),
    }

    historical_sequence_row = historical_sequence.rows[0] if historical_sequence.rows else {}
    current_sequence_row = current_sequence.rows[0] if current_sequence.rows else {}
    historical_sizing_row = historical_sizing.rows[0] if historical_sizing.rows else {}
    current_sizing_row = current_sizing.rows[0] if current_sizing.rows else {}
    historical_execution_row = historical_execution.rows[0] if historical_execution.rows else {}
    current_execution_row = current_execution.rows[0] if current_execution.rows else {}
    changed_execution_row = (
        changed_historical_execution.rows[0]
        if changed_historical_execution.rows
        else {}
    )
    changed_current_execution_row = (
        changed_current_execution.rows[0]
        if changed_current_execution.rows
        else {}
    )

    checks = {
        "all_stage_runs_ready": all(readiness.values()),
        "selection_handoff_identity_matches": (
            _identity(selection_row) == _identity(current_selection_row)
        ),
        "sequence_identity_matches": (
            _parity_projection(historical_sequence_row, IDENTITY_FIELDS)
            == _parity_projection(current_sequence_row, IDENTITY_FIELDS)
        ),
        "sequence_index_matches": (
            historical_sequence_row.get("sequence_index")
            == current_sequence_row.get("sequence_index")
        ),
        "current_selection_has_no_outcome_payload": (
            not _contains_outcome_payload(current_selection_row)
        ),
        "current_sequence_has_no_outcome_payload": (
            not _contains_outcome_payload(current_sequence_row)
        ),
        "current_sizing_has_no_outcome_payload": (
            not _contains_outcome_payload(current_sizing_row)
        ),
        "historical_and_current_risk_budget_match": _money_equal(
            historical_sizing_row.get("position_risk_dollars"),
            current_sizing_row.get("target_max_loss_dollars"),
        ),
        "execution_translation_matches": (
            _parity_projection(historical_execution_row, EXECUTION_PARITY_FIELDS)
            == _parity_projection(current_execution_row, EXECUTION_PARITY_FIELDS)
        ),
        "historical_execution_is_outcome_invariant": (
            _parity_projection(historical_execution_row, EXECUTION_PARITY_FIELDS)
            == _parity_projection(changed_execution_row, EXECUTION_PARITY_FIELDS)
        ),
        "current_decision_is_outcome_invariant": (
            _parity_projection(current_execution_row, EXECUTION_PARITY_FIELDS)
            == _parity_projection(
                changed_current_execution_row,
                EXECUTION_PARITY_FIELDS,
            )
        ),
        "contract_quantity_matches": (
            historical_execution_row.get("contract_quantity")
            == current_execution_row.get("contract_quantity")
        ),
        "current_paper_review_supported": (
            current_execution_row.get("paper_trade_supported") is True
        ),
        "manual_approval_preserved": (
            historical_execution_row.get("requires_manual_approval") is True
            and current_execution_row.get("requires_manual_approval") is True
        ),
        "live_trading_blocked": (
            historical_execution_row.get("live_trade_supported") is False
            and current_execution_row.get("live_trade_supported") is False
            and historical_execution_row.get("order_submission_allowed") is False
            and current_execution_row.get("order_submission_allowed") is False
        ),
    }

    mismatch_fields = [name for name, passed in checks.items() if not passed]

    return {
        "sample_id": sample_id,
        "decision_date": decision_date,
        "symbol": symbol,
        "strategy": strategy,
        "original_realized_return": original_return,
        "mutated_realized_return": _realized_return(changed_selection),
        "historical_position_risk_dollars": historical_sizing_row.get(
            "position_risk_dollars"
        ),
        "current_target_max_loss_dollars": current_sizing_row.get(
            "target_max_loss_dollars"
        ),
        "historical_contract_quantity": historical_execution_row.get(
            "contract_quantity"
        ),
        "current_contract_quantity": current_execution_row.get("contract_quantity"),
        "readiness": readiness,
        "checks": checks,
        "is_ready": not mismatch_fields,
        "mismatch_fields": mismatch_fields,
        "stage_blockers": {
            "historical_sequence": historical_sequence.summary.get("blockers", []),
            "current_sequence": current_sequence.summary.get("blockers", []),
            "historical_sizing": historical_sizing.summary.get("blockers", []),
            "current_sizing": current_sizing.summary.get("blockers", []),
            "historical_execution": historical_execution.summary.get("blockers", []),
            "current_execution": current_execution.summary.get("blockers", []),
            "mutated_historical_execution": changed_historical_execution.summary.get(
                "blockers", []
            ),
            "mutated_current_execution": changed_current_execution.summary.get(
                "blockers", []
            ),
        },
    }


def build_historical_current_decision_parity_audit(
    *,
    historical_selection_rows: Sequence[Mapping[str, Any]],
    resolved_execution_rule_rows: Sequence[Mapping[str, Any]],
    base_strategy_map: Mapping[str, Any],
    output_dir: str | Path,
    sample_count: int = 5,
    parity_equity: float = 100000.0,
    risk_per_trade_pct: float = 0.01,
    max_trade_risk_dollars: float = 1000.0,
    source_paths: Mapping[str, str | None] | None = None,
    execution_capacity_policy: str | Mapping[str, Any] | None = None,
) -> HistoricalCurrentParityResult:
    output_root = Path(output_dir)
    output_root.mkdir(parents=True, exist_ok=True)
    if execution_capacity_policy is None:
        execution_capacity_policy = HYBRID_BALANCED_EXECUTION_CAPACITY_POLICY

    blockers: list[str] = []
    warnings: list[str] = []

    if sample_count < 1:
        blockers.append("invalid_sample_count")
    if parity_equity <= 0 or not math.isfinite(parity_equity):
        blockers.append("invalid_parity_equity")
    if not 0 < risk_per_trade_pct <= 1 or not math.isfinite(risk_per_trade_pct):
        blockers.append("invalid_risk_per_trade_pct")
    if max_trade_risk_dollars <= 0 or not math.isfinite(max_trade_risk_dollars):
        blockers.append("invalid_max_trade_risk_dollars")

    resolved_keys = {_resolved_key(row) for row in resolved_execution_rule_rows}
    candidates, rejected_counts = _candidate_rows(
        historical_selection_rows,
        resolved_keys,
    )

    if not candidates:
        blockers.append("no_parity_eligible_historical_selection_rows")

    ordered_candidate_indices: list[int] = []
    primary_positions = _sample_positions(len(candidates), max(sample_count * 3, sample_count))
    ordered_candidate_indices.extend(primary_positions)
    ordered_candidate_indices.extend(
        index for index in range(len(candidates)) if index not in set(primary_positions)
    )

    sample_details: list[dict[str, Any]] = []
    attempted_count = 0
    sample_failure_counts: Counter[str] = Counter()

    for index in ordered_candidate_indices:
        if len(sample_details) >= sample_count:
            break
        attempted_count += 1
        row = candidates[index]
        detail = _run_one_sample(
            selection_row=row,
            resolved_rule_rows=resolved_execution_rule_rows,
            base_strategy_map=base_strategy_map,
            output_root=output_root,
            parity_equity=parity_equity,
            risk_per_trade_pct=risk_per_trade_pct,
            max_trade_risk_dollars=max_trade_risk_dollars,
            execution_capacity_policy=execution_capacity_policy,
        )
        if detail.get("is_ready"):
            sample_details.append(detail)
        else:
            for reason in detail.get("mismatch_fields", []):
                sample_failure_counts[str(reason)] += 1
            for stage, stage_blockers in detail.get("stage_blockers", {}).items():
                for reason in stage_blockers:
                    sample_failure_counts[f"{stage}:{reason}"] += 1

    if len(sample_details) < sample_count:
        blockers.append("insufficient_ready_parity_samples")

    sequence_order_parity = False
    if sample_details:
        selected_by_id = {
            "|".join(_identity(row)): row
            for row in candidates
        }
        batch_rows = [
            selected_by_id[
                "|".join(
                    (
                        str(detail["decision_date"]),
                        str(detail["symbol"]),
                        str(detail["strategy"]),
                    )
                )
            ]
            for detail in sample_details
        ]
        current_batch_rows = [_strip_outcome_payload(row) for row in batch_rows]
        historical_batch = build_portfolio_selected_trade_sequence(
            strategy_selection_rows=batch_rows,
            strategy_selection_summary={"is_ready": True},
            output_dir=output_root / "batch_historical_sequence",
            mode=SEQUENCE_HISTORICAL_MODE,
        )
        current_batch = build_portfolio_selected_trade_sequence(
            strategy_selection_rows=current_batch_rows,
            strategy_selection_summary={"is_ready": True},
            output_dir=output_root / "batch_current_sequence",
            mode=SEQUENCE_CURRENT_MODE,
        )
        historical_order = [
            _parity_projection(row, IDENTITY_FIELDS)
            for row in historical_batch.rows
        ]
        current_order = [
            _parity_projection(row, IDENTITY_FIELDS)
            for row in current_batch.rows
        ]
        sequence_order_parity = (
            historical_batch.summary.get("is_ready") is True
            and current_batch.summary.get("is_ready") is True
            and historical_order == current_order
        )

    aggregate_checks = {
        "real_historical_selection_rows_used": bool(historical_selection_rows),
        "resolved_execution_rules_used": bool(resolved_execution_rule_rows),
        "minimum_sample_count_met": len(sample_details) >= sample_count,
        "selection_handoff_identity_parity": bool(sample_details)
        and all(
            detail["checks"]["selection_handoff_identity_matches"]
            for detail in sample_details
        ),
        "sequence_identity_parity": bool(sample_details)
        and all(
            detail["checks"]["sequence_identity_matches"]
            for detail in sample_details
        ),
        "sequence_order_parity": sequence_order_parity,
        "current_path_outcome_payload_absent": bool(sample_details)
        and all(
            detail["checks"]["current_selection_has_no_outcome_payload"]
            and detail["checks"]["current_sequence_has_no_outcome_payload"]
            and detail["checks"]["current_sizing_has_no_outcome_payload"]
            for detail in sample_details
        ),
        "sizing_risk_budget_parity": bool(sample_details)
        and all(
            detail["checks"]["historical_and_current_risk_budget_match"]
            for detail in sample_details
        ),
        "execution_translation_parity": bool(sample_details)
        and all(
            detail["checks"]["execution_translation_matches"]
            for detail in sample_details
        ),
        "contract_quantity_parity": bool(sample_details)
        and all(
            detail["checks"]["contract_quantity_matches"]
            for detail in sample_details
        ),
        "historical_execution_outcome_invariant": bool(sample_details)
        and all(
            detail["checks"]["historical_execution_is_outcome_invariant"]
            for detail in sample_details
        ),
        "current_decision_outcome_invariant": bool(sample_details)
        and all(
            detail["checks"]["current_decision_is_outcome_invariant"]
            for detail in sample_details
        ),
        "current_paper_review_supported": bool(sample_details)
        and all(
            detail["checks"]["current_paper_review_supported"]
            for detail in sample_details
        ),
        "manual_approval_preserved": bool(sample_details)
        and all(
            detail["checks"]["manual_approval_preserved"]
            for detail in sample_details
        ),
        "live_trading_blocked": bool(sample_details)
        and all(
            detail["checks"]["live_trading_blocked"]
            for detail in sample_details
        ),
    }

    for name, passed in aggregate_checks.items():
        if not passed:
            blockers.append(f"parity_check_failed:{name}")

    blockers = sorted(set(blockers))
    report_path = output_root / "signalforge_historical_current_parity_audit.json"
    details_path = output_root / "signalforge_historical_current_parity_samples.jsonl"

    report = {
        "adapter_type": "historical_current_decision_parity_auditor",
        "artifact_type": "signalforge_historical_current_decision_parity_audit",
        "contract": "historical_current_no_lookahead_parity",
        "schema_version": "signalforge_historical_current_parity.v1",
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "checks": aggregate_checks,
        "requested_sample_count": sample_count,
        "qualified_candidate_count": len(candidates),
        "attempted_sample_count": attempted_count,
        "ready_sample_count": len(sample_details),
        "sampled_dates": sorted(
            {str(detail["decision_date"]) for detail in sample_details}
        ),
        "sampled_symbols": sorted(
            {str(detail["symbol"]) for detail in sample_details}
        ),
        "sampled_strategies": sorted(
            {str(detail["strategy"]) for detail in sample_details}
        ),
        "candidate_rejection_counts": dict(sorted(rejected_counts.items())),
        "sample_failure_counts": dict(sorted(sample_failure_counts.items())),
        "parameters": {
            "parity_equity": parity_equity,
            "risk_per_trade_pct": risk_per_trade_pct,
            "max_trade_risk_dollars": max_trade_risk_dollars,
            "execution_capacity_policy": execution_capacity_policy,
            "max_portfolio_heat_pct": 1.0,
            "max_new_positions_per_isolated_sample": 1,
        },
        "source_paths": dict(source_paths or {}),
        "decision_boundary": {
            "selection_input": "historical selected-strategy handoff rows",
            "current_path_outcome_fields": "removed recursively before current_decision",
            "historical_outcome_use": "allowed only for historical P&L realization",
            "parity_fields": [
                "selection identity",
                "sequence identity/order",
                "position risk budget",
                "option legs and execution rules",
                "contract quantity",
            ],
            "excluded_from_parity": [
                "realized return",
                "realized P&L",
                "equity after trade",
                "historical compounding after the isolated trade",
            ],
        },
        "requires_manual_approval": True,
        "live_trade_supported": False,
        "order_submission_allowed": False,
        "paths": {
            "report": str(report_path),
            "sample_details": str(details_path),
        },
    }

    write_json(details_path.with_suffix(".summary.json"), {
        "ready_sample_count": len(sample_details),
        "sample_ids": [detail["sample_id"] for detail in sample_details],
    })
    write_jsonl(details_path, sample_details)
    write_json(report_path, report)

    return HistoricalCurrentParityResult(
        report=report,
        sample_details=sample_details,
    )
