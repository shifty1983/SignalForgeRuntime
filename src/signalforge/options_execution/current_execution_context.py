from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterator

from signalforge.engines.strategy_selection.resolved_strategy_execution_rules_v21 import (
    build_resolved_rules,
)
from signalforge.engines.strategy_selection.strategy_structure_availability_v21 import (
    STRATEGY_NAMES,
    build_strategy_structure_availability,
)
from signalforge.options_execution.metric_driven_execution_overlay import (
    build_metric_driven_execution_overlay,
)
from signalforge.options_execution.metric_driven_execution_overlay_v21 import (
    augment_overlay,
)
from signalforge.options_execution.rolling_symbol_execution_metrics import (
    summarize_window,
)
from signalforge.options_execution.symbol_date_execution_metrics import (
    CURRENT_DECISION_MODE,
    build_symbol_date_execution_metrics_from_jsonl,
)


DEFAULT_LOOKBACK_CALENDAR_DAYS = 180
DEFAULT_ROLLING_WINDOW = 60


@dataclass(frozen=True)
class CurrentExecutionContextResult:
    summary: dict[str, Any]


def read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            value = json.loads(line)
            if isinstance(value, dict):
                yield value


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")


def _normalized_date(value: str) -> str:
    return date.fromisoformat(str(value)[:10]).isoformat()


def _build_current_rolling_metrics(
    *,
    symbol_date_metrics_path: Path,
    decision_date: str,
    rolling_window: int,
    output_dir: Path,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    rows_path = output_dir / "signalforge_rolling_symbol_execution_metrics.jsonl"
    summary_path = output_dir / "signalforge_rolling_symbol_execution_metrics_summary.json"

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    duplicate_keys: list[tuple[str, str]] = []
    seen_keys: set[tuple[str, str]] = set()
    bad_row_count = 0

    for row in read_jsonl(symbol_date_metrics_path):
        symbol = str(row.get("symbol") or row.get("underlying_symbol") or "").strip().upper()
        quote_date = str(row.get("quote_date") or "").strip()[:10]
        if not symbol or not quote_date:
            bad_row_count += 1
            continue
        if quote_date > decision_date:
            continue
        key = (symbol, quote_date)
        if key in seen_keys:
            duplicate_keys.append(key)
        seen_keys.add(key)
        normalized = dict(row)
        normalized["symbol"] = symbol
        normalized["quote_date"] = quote_date
        grouped[symbol].append(normalized)

    current_symbols = {
        symbol
        for symbol, rows in grouped.items()
        if any(row["quote_date"] == decision_date for row in rows)
    }

    output_rows: list[dict[str, Any]] = []
    for symbol in sorted(current_symbols):
        rows = sorted(grouped[symbol], key=lambda row: row["quote_date"])
        eligible = [row for row in rows if row["quote_date"] <= decision_date]
        window_rows = eligible[-rolling_window:]
        output_rows.append(
            summarize_window(
                symbol=symbol,
                asof_quote_date=decision_date,
                window_size=rolling_window,
                rows=window_rows,
            )
        )

    _write_jsonl(rows_path, output_rows)

    blockers: list[str] = []
    if bad_row_count:
        blockers.append("bad_symbol_date_metric_rows")
    if duplicate_keys:
        blockers.append("duplicate_symbol_date_metric_keys")
    if not current_symbols:
        blockers.append("no_exact_decision_date_symbol_metrics")
    if len(output_rows) != len(current_symbols):
        blockers.append("current_rolling_output_count_mismatch")

    summary = {
        "adapter_type": "current_rolling_symbol_execution_metrics_builder",
        "artifact_type": "signalforge_rolling_symbol_execution_metrics",
        "contract": "rolling_symbol_execution_metrics",
        "mode": CURRENT_DECISION_MODE,
        "decision_date": decision_date,
        "rolling_window": rolling_window,
        "is_ready": not blockers,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "source_symbol_date_metrics_path": str(symbol_date_metrics_path),
        "input_symbol_count": len(grouped),
        "decision_date_symbol_count": len(current_symbols),
        "output_row_count": len(output_rows),
        "sample_limited_symbol_count": sum(
            1 for row in output_rows if row.get("sample_state") == "sample_limited"
        ),
        "minimum_window_observation_count": min(
            (int(row.get("window_observation_count") or 0) for row in output_rows),
            default=0,
        ),
        "maximum_window_observation_count": max(
            (int(row.get("window_observation_count") or 0) for row in output_rows),
            default=0,
        ),
        "paths": {
            "rows_path": str(rows_path),
            "summary_path": str(summary_path),
        },
    }
    _write_json(summary_path, summary)
    return summary


def _resolved_rows_report(path: Path, decision_date: str) -> dict[str, Any]:
    rows = list(read_jsonl(path))
    dates = Counter(
        str(row.get("quote_date") or row.get("asof_quote_date") or "")[:10]
        for row in rows
    )
    symbols = {
        str(row.get("underlying_symbol") or row.get("symbol") or "").strip().upper()
        for row in rows
    }
    strategies = {
        str(row.get("strategy_name") or "").strip()
        for row in rows
    }
    states = Counter(str(row.get("final_execution_state") or "unknown") for row in rows)
    return {
        "row_count": len(rows),
        "symbol_count": len({value for value in symbols if value}),
        "strategy_count": len({value for value in strategies if value}),
        "date_counts": dict(sorted(dates.items())),
        "decision_date_only": set(dates) == {decision_date},
        "final_execution_state_counts": dict(sorted(states.items())),
    }


def build_current_execution_context(
    *,
    contract_features_path: Path,
    base_strategy_map_path: Path,
    decision_date: str,
    output_dir: Path,
    lookback_calendar_days: int = DEFAULT_LOOKBACK_CALENDAR_DAYS,
    rolling_window: int = DEFAULT_ROLLING_WINDOW,
) -> CurrentExecutionContextResult:
    normalized_decision_date = _normalized_date(decision_date)
    if lookback_calendar_days < rolling_window:
        raise ValueError(
            "lookback_calendar_days must be at least as large as rolling_window"
        )
    if rolling_window < 1:
        raise ValueError("rolling_window must be positive")

    output_dir.mkdir(parents=True, exist_ok=True)
    summary_path = output_dir / "signalforge_current_execution_context_summary.json"

    blockers: list[str] = []
    stage_summaries: dict[str, dict[str, Any]] = {}

    if not contract_features_path.is_file():
        blockers.append("missing_option_contract_execution_features")
    if not base_strategy_map_path.is_file():
        blockers.append("missing_base_strategy_execution_map")

    if blockers:
        summary = {
            "adapter_type": "current_execution_context_builder",
            "artifact_type": "signalforge_current_execution_context",
            "contract": "current_execution_context",
            "schema_version": "signalforge_current_execution_context.v1",
            "mode": CURRENT_DECISION_MODE,
            "decision_date": normalized_decision_date,
            "is_ready": False,
            "blocker_count": len(blockers),
            "blockers": blockers,
            "decision_state": "current_execution_context_blocked",
            "stage_summaries": stage_summaries,
            "requires_manual_approval": True,
            "paper_execution_supported": False,
            "live_execution_supported": False,
            "order_intent": None,
            "paths": {"summary_path": str(summary_path)},
        }
        _write_json(summary_path, summary)
        return CurrentExecutionContextResult(summary=summary)

    start_date = (
        date.fromisoformat(normalized_decision_date)
        - timedelta(days=lookback_calendar_days)
    ).isoformat()

    exact_contract_dir = output_dir / "00_current_contract_features"
    exact_contract_rows_path = (
        exact_contract_dir / "signalforge_option_contract_execution_features_v21.jsonl"
    )

    symbol_date_dir = output_dir / "01_symbol_date_execution_metrics"
    stage_summaries["symbol_date_execution_metrics"] = (
        build_symbol_date_execution_metrics_from_jsonl(
            contract_features_path=contract_features_path,
            output_dir=symbol_date_dir,
            mode=CURRENT_DECISION_MODE,
            decision_date=normalized_decision_date,
            start_date=start_date,
            end_date=normalized_decision_date,
            decision_contract_rows_path=exact_contract_rows_path,
        )
    )

    symbol_date_summary = stage_summaries["symbol_date_execution_metrics"]
    symbol_date_rows_path = Path(symbol_date_summary["paths"]["rows_path"])

    if symbol_date_summary["is_ready"]:
        stage_summaries["rolling_symbol_execution_metrics"] = (
            _build_current_rolling_metrics(
                symbol_date_metrics_path=symbol_date_rows_path,
                decision_date=normalized_decision_date,
                rolling_window=rolling_window,
                output_dir=output_dir / "02_rolling_symbol_execution_metrics",
            )
        )
    else:
        stage_summaries["rolling_symbol_execution_metrics"] = {
            "is_ready": False,
            "blockers": ["upstream_symbol_date_execution_metrics_not_ready"],
        }

    rolling_summary = stage_summaries["rolling_symbol_execution_metrics"]

    if rolling_summary.get("is_ready"):
        stage_summaries["metric_driven_execution_overlay"] = (
            build_metric_driven_execution_overlay(
                rolling_metrics_path=Path(rolling_summary["paths"]["rows_path"]),
                output_dir=output_dir / "03_metric_driven_execution_overlay",
                base_strategy_map_path=base_strategy_map_path,
                selected_window=f"rolling_{rolling_window}d",
            )
        )
    else:
        stage_summaries["metric_driven_execution_overlay"] = {
            "is_ready": False,
            "blockers": ["upstream_rolling_symbol_execution_metrics_not_ready"],
        }

    overlay_summary = stage_summaries["metric_driven_execution_overlay"]

    if overlay_summary.get("is_ready"):
        stage_summaries["metric_driven_execution_overlay_v21"] = augment_overlay(
            metric_overlay_path=Path(overlay_summary["paths"]["rows_path"]),
            contract_features_path=exact_contract_rows_path,
            output_dir=output_dir / "04_metric_driven_execution_overlay_v21",
        )
    else:
        stage_summaries["metric_driven_execution_overlay_v21"] = {
            "is_ready": False,
            "blockers": ["upstream_metric_driven_execution_overlay_not_ready"],
        }

    stage_summaries["strategy_structure_availability_v21"] = (
        build_strategy_structure_availability(
            contract_features_path=exact_contract_rows_path,
            output_dir=output_dir / "05_strategy_structure_availability_v21",
            keep_sqlite=False,
        )
        if exact_contract_rows_path.is_file()
        else {
            "is_ready": False,
            "blockers": ["missing_exact_decision_date_contract_features"],
        }
    )

    overlay_v21_summary = stage_summaries["metric_driven_execution_overlay_v21"]
    availability_summary = stage_summaries["strategy_structure_availability_v21"]

    if overlay_v21_summary.get("is_ready") and availability_summary.get("is_ready"):
        stage_summaries["resolved_strategy_execution_rules_v21"] = build_resolved_rules(
            metric_overlay_path=Path(overlay_v21_summary["paths"]["rows_path"]),
            strategy_structure_availability_path=Path(
                availability_summary["paths"]["rows_path"]
            ),
            output_dir=output_dir / "06_resolved_strategy_execution_rules_v21",
        )
    else:
        stage_summaries["resolved_strategy_execution_rules_v21"] = {
            "is_ready": False,
            "blockers": ["upstream_execution_context_stage_not_ready"],
        }

    for stage_name, stage_summary in stage_summaries.items():
        if not stage_summary.get("is_ready"):
            blockers.append(f"{stage_name}_not_ready")

    resolved_summary = stage_summaries["resolved_strategy_execution_rules_v21"]
    resolved_report: dict[str, Any] = {
        "row_count": 0,
        "symbol_count": 0,
        "strategy_count": 0,
        "date_counts": {},
        "decision_date_only": False,
        "final_execution_state_counts": {},
    }

    if resolved_summary.get("is_ready"):
        resolved_report = _resolved_rows_report(
            Path(resolved_summary["paths"]["rows_path"]),
            normalized_decision_date,
        )
        expected_resolved_rows = (
            symbol_date_summary.get("decision_date_symbol_count", 0)
            * len(STRATEGY_NAMES)
        )
        if resolved_report["row_count"] != expected_resolved_rows:
            blockers.append("resolved_execution_rule_count_mismatch")
        if not resolved_report["decision_date_only"]:
            blockers.append("resolved_execution_rules_not_exact_decision_date")

    blockers = sorted(set(blockers))
    is_ready = not blockers

    summary = {
        "adapter_type": "current_execution_context_builder",
        "artifact_type": "signalforge_current_execution_context",
        "contract": "current_execution_context",
        "schema_version": "signalforge_current_execution_context.v1",
        "mode": CURRENT_DECISION_MODE,
        "decision_date": normalized_decision_date,
        "lookback_calendar_days": lookback_calendar_days,
        "lookback_start_date": start_date,
        "rolling_window": rolling_window,
        "is_ready": is_ready,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "decision_state": (
            "current_execution_context_ready"
            if is_ready
            else "current_execution_context_blocked"
        ),
        "contract_features_path": str(contract_features_path),
        "base_strategy_map_path": str(base_strategy_map_path),
        "decision_date_symbol_count": symbol_date_summary.get(
            "decision_date_symbol_count", 0
        ),
        "resolved_execution_report": resolved_report,
        "stage_summaries": stage_summaries,
        "requires_manual_approval": True,
        "paper_execution_supported": is_ready,
        "live_execution_supported": False,
        "order_intent": None,
        "automatic_action": None,
        "paths": {
            "summary_path": str(summary_path),
            "exact_contract_features_path": str(exact_contract_rows_path),
            "resolved_execution_rules_path": (
                resolved_summary.get("paths", {}).get("rows_path")
                if resolved_summary.get("is_ready")
                else None
            ),
        },
    }
    _write_json(summary_path, summary)
    return CurrentExecutionContextResult(summary=summary)
