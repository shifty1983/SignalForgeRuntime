from __future__ import annotations

import argparse
import copy
import hashlib
import json
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence


DEFAULT_CANONICAL_ROOT = Path("data/canonical/signalforge_pipeline")
DEFAULT_CONFIG_PATH = Path("config/daily_core_decision_v2.json")
DEFAULT_OUTPUT_ROOT = Path("artifacts/historical_execution_debit_cap_rebuild")
DEFAULT_SCENARIOS = (2, 3, 5, 10)
READY_TRANSLATION_STATE = "historical_execution_translation_ready"
DEBIT_CAP_BLOCKER = "entry_mid_debit_above_max_pct_of_width"

# These are row-level historical quote/risk inconsistencies. They are
# legitimate no-trade reasons and may be used to filter a trade before the
# next sizing pass. Structural translation blockers remain fatal.
HISTORICAL_FILTERABLE_SYSTEM_BLOCKERS = {
    "invalid_credit_strategy_max_loss",
    "invalid_credit_strategy_net_price",
    "invalid_debit_strategy_net_price",
}


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(8 * 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object: {path}")
    return value


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return list(iter_jsonl(path))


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


def find_file(
    root: Path,
    filename: str,
    *,
    required: bool = True,
) -> Path | None:
    exact = root / filename
    if exact.is_file():
        return exact

    matches = sorted(root.rglob(filename)) if root.exists() else []
    if len(matches) == 1:
        return matches[0]

    if required:
        raise RuntimeError(
            f"Could not uniquely resolve {filename} under {root}; "
            f"matches={matches}"
        )
    return matches[0] if matches else None


def normalize_text(value: Any) -> str:
    return str(value or "").strip()


def row_identity(row: Mapping[str, Any]) -> str:
    trade_key = normalize_text(row.get("trade_key"))
    if trade_key:
        return f"trade_key:{trade_key}"

    sequence_id = normalize_text(row.get("sequence_id"))
    if sequence_id:
        return f"sequence_id:{sequence_id}"

    decision_date = normalize_text(
        row.get("decision_date")
        or row.get("quote_date")
        or row.get("date")
    )
    symbol = normalize_text(
        row.get("symbol")
        or row.get("underlying_symbol")
        or row.get("asset_symbol")
    ).upper()
    strategy = normalize_text(
        row.get("strategy")
        or row.get("selected_strategy")
        or row.get("strategy_name")
    ).lower()

    if decision_date and symbol and strategy:
        return f"fallback:{decision_date}|{symbol}|{strategy}"

    raise RuntimeError(
        "Unable to construct a stable trade identity from row: "
        + json.dumps(dict(row), sort_keys=True, default=str)[:1000]
    )


def _as_string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item)]
    if value in (None, ""):
        return []
    return [str(value)]


def merge_block_details(
    existing: dict[str, dict[str, Any]],
    incoming: Mapping[str, Mapping[str, Any]],
) -> None:
    for identity, detail in incoming.items():
        current = existing.setdefault(
            identity,
            {
                "translation_states": [],
                "translation_blockers": [],
                "translation_warnings": [],
            },
        )
        current["translation_states"] = sorted(
            set(current["translation_states"])
            | set(_as_string_list(detail.get("translation_states")))
            | set(_as_string_list(detail.get("translation_state")))
        )
        current["translation_blockers"] = sorted(
            set(current["translation_blockers"])
            | set(_as_string_list(detail.get("translation_blockers")))
        )
        current["translation_warnings"] = sorted(
            set(current["translation_warnings"])
            | set(_as_string_list(detail.get("translation_warnings")))
        )


def translation_usable_for_historical_filtering(
    *,
    summary: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
) -> tuple[bool, dict[str, Any]]:
    """Allow only explicit row-level invalid-price blockers during filtering."""

    summary_blockers = set(
        _as_string_list(summary.get("blockers"))
    )

    row_system_blockers = {
        reason
        for row in rows
        for reason in _as_string_list(
            row.get("system_blockers")
        )
    }

    unsupported_blockers = sorted(
        summary_blockers
        - HISTORICAL_FILTERABLE_SYSTEM_BLOCKERS
    )
    unproven_summary_blockers = sorted(
        summary_blockers
        - row_system_blockers
    )

    usable = (
        summary.get("is_ready") is True
        or (
            bool(summary_blockers)
            and not unsupported_blockers
            and not unproven_summary_blockers
        )
    )

    diagnostics = {
        "is_ready": summary.get("is_ready"),
        "summary_blockers": sorted(summary_blockers),
        "row_system_blockers": sorted(row_system_blockers),
        "unsupported_blockers": unsupported_blockers,
        "unproven_summary_blockers": unproven_summary_blockers,
        "usable_for_historical_filtering": usable,
    }
    return usable, diagnostics


def blocked_sized_trades(
    *,
    sizing_rows: Sequence[Mapping[str, Any]],
    translation_rows: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    sized_identities = {
        row_identity(row)
        for row in sizing_rows
        if str(row.get("sizing_state") or "").lower() == "sized"
    }

    result: dict[str, dict[str, Any]] = {}

    for row in translation_rows:
        identity = row_identity(row)
        if identity not in sized_identities:
            continue

        state = str(row.get("translation_state") or "")
        if state == READY_TRANSLATION_STATE:
            continue

        blockers = _as_string_list(row.get("translation_blockers"))
        if not blockers:
            blockers = [f"translation_state:{state or 'unknown'}"]

        result[identity] = {
            "translation_state": state,
            "translation_states": [state],
            "translation_blockers": blockers,
            "translation_warnings": _as_string_list(
                row.get("translation_warnings")
            ),
            "symbol": row.get("symbol"),
            "decision_date": row.get("decision_date"),
            "strategy": row.get("strategy"),
            "trade_key": row.get("trade_key"),
            "sequence_id": row.get("sequence_id"),
        }

    return result


def apply_execution_blocks_to_sequence(
    sequence_rows: Sequence[Mapping[str, Any]],
    blocked_details: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []

    for source_row in sequence_rows:
        row = copy.deepcopy(dict(source_row))
        identity = row_identity(row)
        detail = blocked_details.get(identity)

        if detail is not None:
            blockers = _as_string_list(
                detail.get("translation_blockers")
            )
            states = _as_string_list(
                detail.get("translation_states")
            )
            warnings = _as_string_list(
                detail.get("translation_warnings")
            )

            inherited_reasons = _as_string_list(
                row.get("portfolio_skip_reasons")
            )
            execution_reasons = [
                f"execution_translation:{reason}"
                for reason in blockers
            ]
            if not execution_reasons:
                execution_reasons = [
                    f"execution_translation_state:{state}"
                    for state in states
                ]

            row["portfolio_usable"] = False
            row["portfolio_skip_reasons"] = sorted(
                set(inherited_reasons)
                | {"execution_translation_gate"}
                | set(execution_reasons)
            )
            row["execution_translation_gate"] = {
                "state": "blocked_from_historical_portfolio",
                "translation_states": states,
                "translation_blockers": blockers,
                "translation_warnings": warnings,
            }

        output.append(row)

    return output


def build_filtered_sequence_summary(
    *,
    base_summary: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
    blocked_details: Mapping[str, Mapping[str, Any]],
    rows_path: Path,
    summary_path: Path,
) -> dict[str, Any]:
    skip_reason_counts = Counter(
        reason
        for row in rows
        if not bool(row.get("portfolio_usable"))
        for reason in _as_string_list(row.get("portfolio_skip_reasons"))
    )
    blocker_counts = Counter(
        reason
        for detail in blocked_details.values()
        for reason in _as_string_list(
            detail.get("translation_blockers")
        )
    )

    summary = copy.deepcopy(dict(base_summary))
    summary.update(
        {
            "adapter_type": (
                "historical_execution_eligible_selected_trade_sequence_builder"
            ),
            "artifact_type": (
                "signalforge_historical_execution_eligible_selected_trade_sequence"
            ),
            "contract": (
                "historical_execution_eligible_selected_trade_sequence"
            ),
            "is_ready": True,
            "blocker_count": 0,
            "blockers": [],
            "sequenced_trade_count": len(rows),
            "portfolio_usable_trade_count": sum(
                bool(row.get("portfolio_usable")) for row in rows
            ),
            "portfolio_skipped_trade_count": sum(
                not bool(row.get("portfolio_usable")) for row in rows
            ),
            "execution_blocked_trade_count": len(blocked_details),
            "execution_blocker_counts": dict(
                sorted(blocker_counts.items())
            ),
            "skip_reason_counts": dict(
                sorted(skip_reason_counts.items())
            ),
            "paths": {
                "rows_path": str(rows_path),
                "summary_path": str(summary_path),
            },
        }
    )
    return summary


def nested_get(value: Mapping[str, Any] | None, path: str) -> Any:
    current: Any = value
    for component in path.split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(component)
    return current


def compact_metrics(report: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(report, Mapping):
        return {}

    return {
        "is_ready": report.get("is_ready"),
        "blocker_count": report.get("blocker_count"),
        "ending_equity": nested_get(report, "overview.ending_equity"),
        "total_return_pct": nested_get(
            report,
            "overview.total_return_pct",
        ),
        "cagr": nested_get(report, "overview.cagr"),
        "max_drawdown_pct": nested_get(
            report,
            "risk_metrics.max_drawdown_pct",
        ),
        "trade_count": nested_get(
            report,
            "trade_metrics.trade_count",
        ),
        "win_rate": nested_get(
            report,
            "trade_metrics.win_rate",
        ),
        "profit_factor": nested_get(
            report,
            "trade_metrics.profit_factor",
        ),
        "annualized_sharpe": nested_get(
            report,
            "daily_metrics.annualized_sharpe",
        ),
        "annualized_sortino": nested_get(
            report,
            "daily_metrics.annualized_sortino",
        ),
    }


def compact_equity(summary: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(summary, Mapping):
        return {}
    return {
        "is_ready": summary.get("is_ready"),
        "blocker_count": summary.get("blocker_count"),
        "sized_trade_count": summary.get("sized_trade_count"),
        "ending_equity": summary.get("ending_equity"),
        "total_return_pct": summary.get("total_return_pct"),
        "max_drawdown_pct": summary.get("max_drawdown_pct"),
        "max_drawdown_dollars": summary.get(
            "max_drawdown_dollars"
        ),
        "max_drawdown_date": summary.get("max_drawdown_date"),
    }


def locate_old_equity_summary(
    canonical_root: Path,
    branch: str,
) -> Path | None:
    for stage_name in (
        "25A_equity_reconstruction_return_bound_sensitivity",
        "25_equity_reconstruction_return_bound_sensitivity",
    ):
        stage = canonical_root / stage_name / branch
        path = find_file(
            stage,
            "signalforge_portfolio_equity_reconstruction_summary.json",
            required=False,
        )
        if path is not None:
            return path
    return None


def locate_old_metrics_reports(
    canonical_root: Path,
    branch: str,
) -> list[Path]:
    results: list[Path] = []
    for stage_name in (
        "26A_portfolio_metrics_return_bound_sensitivity",
        "26_portfolio_metrics_return_bound_sensitivity",
    ):
        stage = canonical_root / stage_name / branch
        path = find_file(
            stage,
            "signalforge_portfolio_metrics_report.json",
            required=False,
        )
        if path is not None:
            results.append(path)
    return results


def load_project_engines():
    from signalforge.engines.execution import (
        translation_rulebook as translation,
    )
    from signalforge.engines.portfolio_construction import (
        position_sizing,
    )
    from signalforge.backtesting import (
        portfolio_equity_reconstruction as equity,
    )
    from signalforge.backtesting import (
        portfolio_metrics_report as metrics,
    )

    return translation, position_sizing, equity, metrics


def copy_builder_outputs(
    source_dir: Path,
    destination_dir: Path,
) -> None:
    destination_dir.mkdir(parents=True, exist_ok=True)
    for path in source_dir.iterdir():
        if path.is_file():
            shutil.copy2(path, destination_dir / path.name)


def format_number(value: Any, digits: int = 2) -> str:
    if isinstance(value, (int, float)):
        return f"{value:,.{digits}f}"
    return "n/a"


def run_rebuild(args: argparse.Namespace) -> dict[str, Any]:
    repo_root = args.repo_root.resolve()
    canonical_root = resolve_repo_path(
        repo_root,
        args.canonical_root,
    )
    config_path = require_file(
        resolve_repo_path(repo_root, args.config),
        "daily-core config",
    )

    output_root = resolve_repo_path(
        repo_root,
        args.output_root,
    )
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

    translation, position_sizing, equity, metrics = (
        load_project_engines()
    )

    config = read_json(config_path)
    input_paths = config.get("input_paths")
    if not isinstance(input_paths, dict):
        raise RuntimeError(
            f"input_paths missing from {config_path}"
        )

    base_map_value = input_paths.get("base_strategy_map")
    if not base_map_value:
        raise RuntimeError(
            f"base_strategy_map missing from {config_path}"
        )
    base_map_path = require_file(
        resolve_repo_path(repo_root, base_map_value),
        "base strategy execution map",
    )
    base_strategy_map = read_json(base_map_path)

    stage10 = (
        canonical_root / "10_resolved_execution_rules_v21"
    )
    resolved_rows_path = require_file(
        stage10
        / "signalforge_resolved_strategy_execution_rules_v21.jsonl",
        "canonical resolved execution-rule rows",
    )

    stage23 = canonical_root / "23_selected_trade_sequence_pruned"
    sequence_rows_path = require_file(
        stage23
        / "signalforge_portfolio_selected_trade_sequence.jsonl",
        "canonical selected-trade sequence rows",
    )
    sequence_summary_path = require_file(
        stage23
        / "signalforge_portfolio_selected_trade_sequence_summary.json",
        "canonical selected-trade sequence summary",
    )

    sequence_rows = read_jsonl(sequence_rows_path)
    sequence_summary = read_json(sequence_summary_path)

    sequence_identities = [row_identity(row) for row in sequence_rows]
    duplicate_sequence_identities = [
        identity
        for identity, count in Counter(sequence_identities).items()
        if count > 1
    ]
    if duplicate_sequence_identities:
        raise RuntimeError(
            "Duplicate selected-sequence identities prevent a guarded "
            f"execution handoff: {duplicate_sequence_identities[:20]}"
        )

    stage24 = (
        canonical_root
        / "24_position_sizing_return_bound_sensitivity"
    )
    stage24_manifest_path = require_file(
        stage24 / "stage24_promotion_manifest.json",
        "canonical stage-24 promotion manifest",
    )
    stage24_manifest = read_json(stage24_manifest_path)

    scenarios = tuple(sorted(set(args.scenarios)))
    branch_inputs: dict[int, dict[str, Any]] = {}
    all_target_rule_keys: set[tuple[str, str, str]] = set()

    _, aliases = translation._strategy_index(base_strategy_map)

    for scenario in scenarios:
        branch = f"max_return_{scenario}"
        branch_dir = stage24 / branch / "position_sizing"
        old_rows_path = require_file(
            find_file(
                branch_dir,
                "signalforge_portfolio_position_sizing_replay.jsonl",
            ),
            f"{branch} canonical position-sizing rows",
        )
        old_summary_path = require_file(
            find_file(
                branch_dir,
                "signalforge_portfolio_position_sizing_replay_summary.json",
            ),
            f"{branch} canonical position-sizing summary",
        )
        old_rows = read_jsonl(old_rows_path)
        old_summary = read_json(old_summary_path)

        branch_inputs[scenario] = {
            "branch": branch,
            "old_rows_path": old_rows_path,
            "old_summary_path": old_summary_path,
            "old_rows": old_rows,
            "old_summary": old_summary,
        }

        for row in old_rows:
            if str(row.get("sizing_state") or "").lower() != "sized":
                continue
            key = (
                translation._symbol(row),
                translation._decision_date(row),
                translation._strategy(row, aliases),
            )
            all_target_rule_keys.add(key)

    matched_rules: dict[
        tuple[str, str, str],
        dict[str, Any],
    ] = {}
    duplicate_rule_keys: list[tuple[str, str, str]] = []

    print(
        "\n--- loading only required resolved execution rules ---"
    )
    print(
        "target sized-trade rule keys:",
        f"{len(all_target_rule_keys):,}",
    )

    for row in iter_jsonl(resolved_rows_path):
        key = translation._resolved_rule_key(row, aliases)
        if key not in all_target_rule_keys:
            continue
        if key in matched_rules:
            duplicate_rule_keys.append(key)
        matched_rules[key] = row

    if duplicate_rule_keys:
        raise RuntimeError(
            "Duplicate resolved execution-rule keys encountered: "
            f"{duplicate_rule_keys[:20]}"
        )

    missing_rule_keys = sorted(
        all_target_rule_keys - set(matched_rules)
    )
    if missing_rule_keys:
        raise RuntimeError(
            "Historical rebuild stopped because sized trades are missing "
            "resolved execution rules. Missing sample: "
            f"{missing_rule_keys[:20]}"
        )

    resolved_rule_rows = list(matched_rules.values())

    print(
        "matched resolved rules:",
        f"{len(resolved_rule_rows):,}",
    )

    starting_equity = float(
        stage24_manifest.get("starting_equity", 100000.0)
    )
    risk_per_trade_pct = float(
        stage24_manifest.get("risk_per_trade_pct", 0.01)
    )
    max_trade_risk_dollars = float(
        stage24_manifest.get(
            "max_trade_risk_dollars",
            1000.0,
        )
    )
    min_realized_return = float(
        stage24_manifest.get("min_realized_return", -1.0)
    )

    scenario_reports: dict[str, Any] = {}
    overall_ready = True

    for scenario in scenarios:
        branch_input = branch_inputs[scenario]
        branch = branch_input["branch"]
        scenario_root = run_dir / branch
        iterations_root = scenario_root / "iterations"
        final_root = scenario_root / "final"

        old_rows = branch_input["old_rows"]
        old_summary = branch_input["old_summary"]

        baseline_translation = (
            translation.build_portfolio_execution_translation_rulebook(
                position_sizing_rows=old_rows,
                position_sizing_summary=old_summary,
                resolved_execution_rule_rows=resolved_rule_rows,
                base_strategy_map=base_strategy_map,
                output_dir=(
                    scenario_root
                    / "baseline_translation_from_canonical_sizing"
                ),
                mode=translation.HISTORICAL_REPLAY_MODE,
            )
        )
        baseline_usable, baseline_diagnostics = (
            translation_usable_for_historical_filtering(
                summary=baseline_translation.summary,
                rows=baseline_translation.rows,
            )
        )
        if not baseline_usable:
            raise RuntimeError(
                f"{branch} baseline translation contains structural "
                f"blockers: {baseline_diagnostics}"
            )

        if baseline_translation.summary.get("is_ready") is not True:
            print(
                f"{branch} baseline row-level historical blockers accepted "
                f"for filtering: "
                f"{baseline_diagnostics['summary_blockers']}"
            )

        blocked_details: dict[str, dict[str, Any]] = {}
        merge_block_details(
            blocked_details,
            blocked_sized_trades(
                sizing_rows=old_rows,
                translation_rows=baseline_translation.rows,
            ),
        )

        stable = False
        iterations_used = 0

        for iteration in range(1, args.max_iterations + 1):
            iterations_used = iteration
            iteration_root = iterations_root / f"iteration_{iteration:02d}"
            selected_dir = iteration_root / "selected_sequence"
            sizing_dir = iteration_root / "position_sizing"
            translation_dir = iteration_root / "execution_translation"

            filtered_rows = apply_execution_blocks_to_sequence(
                sequence_rows,
                blocked_details,
            )
            filtered_rows_path = (
                selected_dir
                / "signalforge_execution_eligible_selected_trade_sequence.jsonl"
            )
            filtered_summary_path = (
                selected_dir
                / "signalforge_execution_eligible_selected_trade_sequence_summary.json"
            )
            filtered_summary = build_filtered_sequence_summary(
                base_summary=sequence_summary,
                rows=filtered_rows,
                blocked_details=blocked_details,
                rows_path=filtered_rows_path,
                summary_path=filtered_summary_path,
            )
            write_jsonl(filtered_rows_path, filtered_rows)
            write_json(filtered_summary_path, filtered_summary)

            sizing_result = (
                position_sizing.build_portfolio_position_sizing_replay(
                    selected_trade_sequence_rows=filtered_rows,
                    selected_trade_sequence_summary=filtered_summary,
                    output_dir=sizing_dir,
                    starting_equity=starting_equity,
                    risk_per_trade_pct=risk_per_trade_pct,
                    max_trade_risk_dollars=max_trade_risk_dollars,
                    min_realized_return=min_realized_return,
                    max_realized_return=float(scenario),
                    mode=position_sizing.HISTORICAL_REPLAY_MODE,
                )
            )
            if sizing_result.summary.get("is_ready") is not True:
                raise RuntimeError(
                    f"{branch} iteration {iteration} sizing not ready: "
                    f"{sizing_result.summary.get('blockers')}"
                )

            translation_result = (
                translation.build_portfolio_execution_translation_rulebook(
                    position_sizing_rows=sizing_result.rows,
                    position_sizing_summary=sizing_result.summary,
                    resolved_execution_rule_rows=resolved_rule_rows,
                    base_strategy_map=base_strategy_map,
                    output_dir=translation_dir,
                    mode=translation.HISTORICAL_REPLAY_MODE,
                )
            )
            iteration_usable, iteration_diagnostics = (
                translation_usable_for_historical_filtering(
                    summary=translation_result.summary,
                    rows=translation_result.rows,
                )
            )
            if not iteration_usable:
                raise RuntimeError(
                    f"{branch} iteration {iteration} translation contains "
                    f"structural blockers: {iteration_diagnostics}"
                )

            newly_blocked = blocked_sized_trades(
                sizing_rows=sizing_result.rows,
                translation_rows=translation_result.rows,
            )
            new_identity_count = sum(
                identity not in blocked_details
                for identity in newly_blocked
            )
            merge_block_details(blocked_details, newly_blocked)

            iteration_report = {
                "iteration": iteration,
                "execution_blocked_trade_count": len(blocked_details),
                "new_execution_blocked_trade_count": new_identity_count,
                "sized_trade_count": sizing_result.summary.get(
                    "sized_trade_count"
                ),
                "translation_state_counts": (
                    translation_result.summary.get(
                        "translation_state_counts",
                        {},
                    )
                ),
                "translation_filtering_diagnostics": (
                    iteration_diagnostics
                ),
            }
            write_json(
                iteration_root / "iteration_summary.json",
                iteration_report,
            )

            if new_identity_count == 0:
                stable = True
                break

        if not stable:
            raise RuntimeError(
                f"{branch} execution/sizing handoff did not stabilize "
                f"within {args.max_iterations} iterations."
            )

        final_selected_dir = final_root / "selected_sequence"
        final_sizing_dir = final_root / "position_sizing"
        final_translation_dir = final_root / "execution_translation"
        final_equity_dir = final_root / "equity"
        final_metrics_dir = final_root / "metrics"

        final_filtered_rows = apply_execution_blocks_to_sequence(
            sequence_rows,
            blocked_details,
        )
        final_rows_path = (
            final_selected_dir
            / "signalforge_execution_eligible_selected_trade_sequence.jsonl"
        )
        final_summary_path = (
            final_selected_dir
            / "signalforge_execution_eligible_selected_trade_sequence_summary.json"
        )
        final_filtered_summary = build_filtered_sequence_summary(
            base_summary=sequence_summary,
            rows=final_filtered_rows,
            blocked_details=blocked_details,
            rows_path=final_rows_path,
            summary_path=final_summary_path,
        )
        write_jsonl(final_rows_path, final_filtered_rows)
        write_json(final_summary_path, final_filtered_summary)

        final_sizing = (
            position_sizing.build_portfolio_position_sizing_replay(
                selected_trade_sequence_rows=final_filtered_rows,
                selected_trade_sequence_summary=final_filtered_summary,
                output_dir=final_sizing_dir,
                starting_equity=starting_equity,
                risk_per_trade_pct=risk_per_trade_pct,
                max_trade_risk_dollars=max_trade_risk_dollars,
                min_realized_return=min_realized_return,
                max_realized_return=float(scenario),
                mode=position_sizing.HISTORICAL_REPLAY_MODE,
            )
        )
        final_translation = (
            translation.build_portfolio_execution_translation_rulebook(
                position_sizing_rows=final_sizing.rows,
                position_sizing_summary=final_sizing.summary,
                resolved_execution_rule_rows=resolved_rule_rows,
                base_strategy_map=base_strategy_map,
                output_dir=final_translation_dir,
                mode=translation.HISTORICAL_REPLAY_MODE,
            )
        )

        residual_blocks = blocked_sized_trades(
            sizing_rows=final_sizing.rows,
            translation_rows=final_translation.rows,
        )
        if residual_blocks:
            raise RuntimeError(
                f"{branch} final sizing still contains "
                f"{len(residual_blocks)} execution-blocked sized trades."
            )

        equity_result = equity.build_portfolio_equity_reconstruction(
            position_sizing_rows=final_sizing.rows,
            position_sizing_summary=final_sizing.summary,
            output_dir=final_equity_dir,
        )
        metrics_result = metrics.build_portfolio_metrics_report(
            equity_curve_rows=equity_result.rows,
            equity_reconstruction_summary=equity_result.summary,
            position_sizing_rows=final_sizing.rows,
            position_sizing_summary=final_sizing.summary,
            output_dir=final_metrics_dir,
        )

        old_equity_path = locate_old_equity_summary(
            canonical_root,
            branch,
        )
        old_equity = (
            read_json(old_equity_path)
            if old_equity_path is not None
            else None
        )
        old_metric_paths = locate_old_metrics_reports(
            canonical_root,
            branch,
        )
        old_metric_reports = [
            {
                "path": str(path),
                "metrics": compact_metrics(read_json(path)),
            }
            for path in old_metric_paths
        ]

        blocker_counts = Counter(
            reason
            for detail in blocked_details.values()
            for reason in _as_string_list(
                detail.get("translation_blockers")
            )
        )
        debit_cap_count = sum(
            DEBIT_CAP_BLOCKER
            in _as_string_list(
                detail.get("translation_blockers")
            )
            for detail in blocked_details.values()
        )

        branch_ready = all(
            (
                stable,
                final_sizing.summary.get("is_ready") is True,
                final_translation.summary.get("is_ready") is True,
                equity_result.summary.get("is_ready") is True,
                metrics_result.report.get("is_ready") is True,
                not residual_blocks,
            )
        )
        overall_ready = overall_ready and branch_ready

        comparison = {
            "artifact_type": (
                "signalforge_historical_execution_debit_cap_scenario_comparison"
            ),
            "scenario": branch,
            "is_ready": branch_ready,
            "stable": stable,
            "iterations_used": iterations_used,
            "execution_blocked_trade_count": len(blocked_details),
            "debit_cap_blocked_trade_count": debit_cap_count,
            "execution_blocker_counts": dict(
                sorted(blocker_counts.items())
            ),
            "old": {
                "position_sizing_rows_path": str(
                    branch_input["old_rows_path"]
                ),
                "position_sizing_summary_path": str(
                    branch_input["old_summary_path"]
                ),
                "sized_trade_count": old_summary.get(
                    "sized_trade_count"
                ),
                "equity_summary_path": (
                    str(old_equity_path)
                    if old_equity_path is not None
                    else None
                ),
                "equity": compact_equity(old_equity),
                "metric_reports": old_metric_reports,
            },
            "new": {
                "selected_sequence_rows_path": str(final_rows_path),
                "selected_sequence_summary_path": str(
                    final_summary_path
                ),
                "position_sizing_rows_path": str(
                    final_sizing.summary.get("paths", {}).get(
                        "rows_path"
                    )
                ),
                "position_sizing_summary_path": str(
                    final_sizing.summary.get("paths", {}).get(
                        "summary_path"
                    )
                ),
                "execution_translation_rows_path": str(
                    final_translation.summary.get("paths", {}).get(
                        "rows_path"
                    )
                ),
                "execution_translation_summary_path": str(
                    final_translation.summary.get("paths", {}).get(
                        "summary_path"
                    )
                ),
                "sized_trade_count": final_sizing.summary.get(
                    "sized_trade_count"
                ),
                "equity": compact_equity(equity_result.summary),
                "metrics": compact_metrics(metrics_result.report),
            },
            "blocked_trade_details": blocked_details,
        }
        comparison_path = (
            scenario_root
            / "signalforge_historical_execution_debit_cap_comparison.json"
        )
        write_json(comparison_path, comparison)
        comparison["comparison_path"] = str(comparison_path)
        scenario_reports[branch] = comparison

    overall_report = {
        "artifact_type": (
            "signalforge_historical_execution_debit_cap_rebuild"
        ),
        "schema_version": (
            "signalforge_historical_execution_debit_cap_rebuild.v1"
        ),
        "created_at_utc": utc_now(),
        "is_ready": overall_ready,
        "state": (
            "parallel_historical_execution_rebuild_ready_for_review"
            if overall_ready
            else "parallel_historical_execution_rebuild_not_ready"
        ),
        "promotion_performed": False,
        "repo_root": str(repo_root),
        "canonical_root": str(canonical_root),
        "run_dir": str(run_dir),
        "inputs": {
            "config_path": str(config_path),
            "base_strategy_map_path": str(base_map_path),
            "base_strategy_map_sha256": sha256_path(base_map_path),
            "resolved_execution_rules_path": str(resolved_rows_path),
            "selected_trade_sequence_rows_path": str(
                sequence_rows_path
            ),
            "selected_trade_sequence_summary_path": str(
                sequence_summary_path
            ),
            "stage24_manifest_path": str(stage24_manifest_path),
            "target_resolved_rule_key_count": len(
                all_target_rule_keys
            ),
            "matched_resolved_rule_count": len(
                resolved_rule_rows
            ),
        },
        "policy": {
            "historical_translation_state_required": (
                READY_TRANSLATION_STATE
            ),
            "execution_blocked_trades_removed_before_resizing": True,
            "compounding_position_sizing_reflowed": True,
            "max_iterations": args.max_iterations,
            "scenarios": list(scenarios),
        },
        "scenario_reports": scenario_reports,
        "next_action": (
            "Review scenario comparisons before promoting or rebuilding "
            "downstream canonical sensitivity and closure stages."
        ),
    }
    overall_path = (
        run_dir
        / "signalforge_historical_execution_debit_cap_rebuild_summary.json"
    )
    overall_report["summary_path"] = str(overall_path)
    write_json(overall_path, overall_report)

    latest_path = (
        output_root
        / "latest_historical_execution_debit_cap_rebuild.json"
    )
    write_json(
        latest_path,
        {
            "state": overall_report["state"],
            "is_ready": overall_ready,
            "run_dir": str(run_dir),
            "summary_path": str(overall_path),
        },
    )

    print("\n--- historical execution rebuild comparison ---")
    print(
        "scenario       old sized   new sized   exec blocked   "
        "debit cap   old equity       new equity"
    )
    for branch, report in scenario_reports.items():
        old_sized = report["old"].get("sized_trade_count")
        new_sized = report["new"].get("sized_trade_count")
        blocked = report.get("execution_blocked_trade_count")
        debit = report.get("debit_cap_blocked_trade_count")
        old_equity_value = report["old"]["equity"].get(
            "ending_equity"
        )
        new_equity_value = report["new"]["equity"].get(
            "ending_equity"
        )
        print(
            f"{branch:14} "
            f"{str(old_sized):>9} "
            f"{str(new_sized):>11} "
            f"{str(blocked):>14} "
            f"{str(debit):>11} "
            f"{format_number(old_equity_value):>16} "
            f"{format_number(new_equity_value):>16}"
        )

    print("\nstate:", overall_report["state"])
    print("is_ready:", overall_ready)
    print("promotion_performed: False")
    print("summary:", overall_path)
    return overall_report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run a non-destructive historical execution-translation "
            "rebuild, remove execution-blocked trades before resizing, "
            "and regenerate equity and portfolio metrics."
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
        "--max-iterations",
        type=int,
        default=5,
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.max_iterations < 1:
        raise SystemExit("--max-iterations must be at least 1")

    report = run_rebuild(args)
    return 0 if report.get("is_ready") is True else 1


if __name__ == "__main__":
    raise SystemExit(main())
