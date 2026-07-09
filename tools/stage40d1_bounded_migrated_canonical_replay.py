from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import subprocess
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()
OUT = REPO / "artifacts/stage40d1_bounded_migrated_canonical_replay"


CANONICAL_ARTIFACTS = [
    {
        "stage": "06_historical_decision_rows",
        "label": "historical_decision_rows",
        "path": "artifacts/canonical_replay_validation/v21_restart_from_corrected_option_layer/06_historical_decision_rows/signalforge_historical_decision_rows.jsonl",
        "required": True,
    },
    {
        "stage": "07_strategy_family_eligibility",
        "label": "strategy_family_eligibility_rows",
        "path": "artifacts/canonical_replay_validation/v21_restart_from_corrected_option_layer/07_strategy_family_eligibility/signalforge_historical_strategy_family_eligibility_enriched_decision_rows.jsonl",
        "required": False,
    },
    {
        "stage": "09_strategy_structure_availability_v21",
        "label": "strategy_structure_availability_v21",
        "path": "artifacts/canonical_replay_validation/v21_restart_from_corrected_option_layer/09_strategy_structure_availability_v21/signalforge_strategy_structure_availability_v21.jsonl",
        "required": False,
    },
    {
        "stage": "10_resolved_execution_rules_v21",
        "label": "resolved_execution_rules_v21",
        "path": "artifacts/canonical_replay_validation/v21_restart_from_corrected_option_layer/10_resolved_execution_rules_v21/signalforge_resolved_strategy_execution_rules_v21.jsonl",
        "required": True,
    },
    {
        "stage": "10a_metric_driven_overlay_v21",
        "label": "metric_driven_execution_overlay_v21",
        "path": "artifacts/canonical_replay_validation/v21_restart_from_corrected_option_layer/10a_metric_driven_overlay_v21/signalforge_metric_driven_execution_overlay_v21.jsonl",
        "required": True,
    },
    {
        "stage": "11_execution_qualified_strategy_candidates",
        "label": "execution_qualified_candidates_v13_v21",
        "path": "artifacts/canonical_replay_validation/v21_restart_from_corrected_option_layer/11_execution_qualified_strategy_candidates/signalforge_repaired_execution_qualified_historical_strategy_candidates_v13_v21.jsonl",
        "required": True,
    },
    {
        "stage": "12_term_structure_augmented",
        "label": "term_structure_augmented_candidates",
        "path": "artifacts/repaired_historical_strategy_candidates_v13_v21_term_structure_augmented_20210601_20260531/signalforge_repaired_execution_qualified_historical_strategy_candidates_v13_v21_term_structure_augmented.jsonl",
        "required": False,
    },
    {
        "stage": "15_selector_candidate_input",
        "label": "selector_candidate_input",
        "path": "artifacts/v13_v21_selector_candidate_input_term_structure_augmented_20210601_20260531/signalforge_v13_v21_primary_execution_qualified_strategy_candidates.jsonl",
        "required": False,
    },
    {
        "stage": "16_leg_selection",
        "label": "leg_selection_rows",
        "path": "artifacts/historical_strategy_leg_selection_rows_20210601_20260531/signalforge_historical_strategy_leg_selection_rows.jsonl",
        "required": False,
    },
    {
        "stage": "18_expectancy",
        "label": "walk_forward_expectancy_rows",
        "path": "artifacts/walk_forward_expectancy_20210601_20260531/signalforge_walk_forward_expectancy_rows.jsonl",
        "required": False,
    },
    {
        "stage": "21_pruned_selection",
        "label": "historical_strategy_selection_rows",
        "path": "artifacts/historical_strategy_selection_rows_20210601_20260531/signalforge_historical_strategy_selection_rows.jsonl",
        "required": False,
    },
    {
        "stage": "23_selected_trade_sequence",
        "label": "selected_trade_sequence",
        "path": "artifacts/portfolio_selected_trade_sequence_20210601_20260531/signalforge_portfolio_selected_trade_sequence.jsonl",
        "required": False,
    },
    {
        "stage": "24_position_sizing",
        "label": "position_sizing_replay",
        "path": "artifacts/portfolio_position_sizing_replay_20210601_20260531/signalforge_portfolio_position_sizing_replay.jsonl",
        "required": False,
    },
    {
        "stage": "24A_value_ranked_allocator",
        "label": "value_ranked_allocator",
        "path": "artifacts/portfolio_value_ranked_allocator_v2_1_20210601_20260531/signalforge_portfolio_value_ranked_allocator_v2_1.jsonl",
        "required": False,
    },
]


CORE_MODULES = [
    "signalforge.engines.behavior.historical_decision_rows_core",
    "signalforge.engines.regime.historical_weekly_regime_index",
    "signalforge.engines.strategy_selection.term_structure_candidate_augmentation",
    "signalforge.engines.strategy_selection.selector_candidate_input",
    "signalforge.engines.strategy_selection.leg_selection",
    "signalforge.engines.strategy_selection.expectancy",
    "signalforge.engines.strategy_selection.expectancy_availability_safe",
    "signalforge.engines.strategy_selection.selection_pipeline",
    "signalforge.engines.strategy_selection.pruned_selection",
    "signalforge.engines.portfolio_construction.selected_trade_sequence",
    "signalforge.engines.portfolio_construction.position_sizing",
    "signalforge.engines.portfolio_construction.value_ranked_allocator",
    "signalforge.engines.portfolio_construction.value_ranked_allocator_v2",
    "signalforge.engines.strategy_selection.resolved_strategy_execution_rules_v21",
    "signalforge.engines.strategy_selection.execution_qualified_historical_strategy_candidates_v21",
    "signalforge.engines.strategy_selection.repaired_historical_strategy_candidates_v13_v21",
    "signalforge.options_execution.metric_driven_execution_overlay_v21",
    "signalforge.options_execution.option_contract_execution_features_v21",
    "signalforge.options_execution.resolved_strategy_execution_rules_v21",
]


WRAPPER_MODULES = [
    "signalforge.backtesting.historical_decision_rows",
    "signalforge.backtesting.historical_strategy_leg_selection_rows_builder",
    "signalforge.backtesting.walk_forward_expectancy_builder",
    "signalforge.backtesting.walk_forward_expectancy_availability_safe_builder",
    "signalforge.backtesting.historical_strategy_selection_cohort_risk_cli",
    "signalforge.backtesting.portfolio_selected_trade_sequence",
    "signalforge.backtesting.portfolio_position_sizing_replay",
    "signalforge.backtesting.portfolio_value_ranked_allocator_v2",
    "signalforge.backtesting.portfolio_value_ranked_allocator_v2_1_cli",
]


CLI_HELP_SMOKES = [
    "src.signalforge.backtesting.historical_strategy_selection_cohort_risk_cli",
    "src.signalforge.backtesting.portfolio_value_ranked_allocator_v2_1_cli",
]


def rel(path: Path) -> str:
    return path.relative_to(REPO).as_posix()


def read_jsonl_sample(path: Path, limit: int = 25) -> tuple[int, list[dict[str, Any]], str | None]:
    rows = []
    count = 0

    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue

                count += 1

                if len(rows) < limit:
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError:
                        rows.append({"_unparsed_line": line[:500]})

        return count, rows, None

    except Exception as exc:
        return 0, [], repr(exc)


def file_head_hash(path: Path, bytes_to_read: int = 1024 * 1024) -> str | None:
    if not path.exists():
        return None

    h = hashlib.sha256()

    with path.open("rb") as handle:
        h.update(handle.read(bytes_to_read))

    return h.hexdigest()


def inspect_artifact(spec: dict[str, Any]) -> dict[str, Any]:
    path = REPO / spec["path"]
    exists = path.exists()

    count = None
    sample_rows = []
    sample_error = None

    if exists and path.suffix.lower() == ".jsonl":
        count, sample_rows, sample_error = read_jsonl_sample(path, 25)

    sample_path = None

    if sample_rows:
        sample_path_obj = OUT / "samples" / f"{spec['stage']}__{spec['label']}__sample25.jsonl"
        sample_path_obj.parent.mkdir(parents=True, exist_ok=True)

        with sample_path_obj.open("w", encoding="utf-8") as handle:
            for row in sample_rows:
                handle.write(json.dumps(row, sort_keys=True) + "\n")

        sample_path = rel(sample_path_obj)

    return {
        "stage": spec["stage"],
        "label": spec["label"],
        "path": spec["path"],
        "required": spec["required"],
        "exists": exists,
        "size_bytes": path.stat().st_size if exists else None,
        "jsonl_row_count": count,
        "sample_row_count": len(sample_rows),
        "sample_error": sample_error,
        "sample_path": sample_path,
        "head_sha256_1mb": file_head_hash(path),
        "is_ready": exists if spec["required"] else True,
    }


def import_report(module_name: str) -> dict[str, Any]:
    try:
        module = importlib.import_module(module_name)
        functions = [
            name
            for name, obj in inspect.getmembers(module)
            if inspect.isfunction(obj) and getattr(obj, "__module__", "") == module.__name__
        ]

        public_functions = [
            name
            for name in functions
            if not name.startswith("_")
        ]

        return {
            "module": module_name,
            "ok": True,
            "file": getattr(module, "__file__", None),
            "function_count": len(functions),
            "public_function_count": len(public_functions),
            "public_functions_sample": public_functions[:25],
            "error": None,
        }

    except Exception as exc:
        return {
            "module": module_name,
            "ok": False,
            "file": None,
            "function_count": 0,
            "public_function_count": 0,
            "public_functions_sample": [],
            "error": repr(exc),
        }


def cli_help_report(module_name: str) -> dict[str, Any]:
    cmd = ["python", "-m", module_name, "--help"]

    try:
        proc = subprocess.run(
            cmd,
            cwd=REPO,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=30,
        )

        return {
            "module": module_name,
            "cmd": " ".join(cmd),
            "returncode": proc.returncode,
            "ok": proc.returncode == 0,
            "output_head": proc.stdout.splitlines()[:40],
        }

    except Exception as exc:
        return {
            "module": module_name,
            "cmd": " ".join(cmd),
            "returncode": None,
            "ok": False,
            "error": repr(exc),
            "output_head": [],
        }


def git(args: list[str]) -> dict[str, Any]:
    proc = subprocess.run(
        ["git", *args],
        cwd=REPO,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    return {
        "cmd": "git " + " ".join(args),
        "returncode": proc.returncode,
        "ok": proc.returncode == 0,
        "output": proc.stdout,
    }


def schema_from_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    keys = {}

    for row in rows:
        if not isinstance(row, dict):
            continue

        for key, value in row.items():
            keys.setdefault(key, set()).add(type(value).__name__)

    return {
        key: sorted(value_types)
        for key, value_types in sorted(keys.items())
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    git_head = git(["log", "--oneline", "-1"])
    git_status = git(["status", "--short"])

    artifact_reports = [inspect_artifact(spec) for spec in CANONICAL_ARTIFACTS]
    core_reports = [import_report(module) for module in CORE_MODULES]
    wrapper_reports = [import_report(module) for module in WRAPPER_MODULES]
    cli_reports = [cli_help_report(module) for module in CLI_HELP_SMOKES]

    schema_reports = []

    for artifact in artifact_reports:
        sample_path = artifact.get("sample_path")
        if not sample_path:
            continue

        sample_full_path = REPO / sample_path
        _, rows, error = read_jsonl_sample(sample_full_path, 25)

        schema_reports.append({
            "stage": artifact["stage"],
            "label": artifact["label"],
            "sample_path": sample_path,
            "sample_error": error,
            "sample_row_count": len(rows),
            "schema": schema_from_rows(rows),
        })

    blockers = []

    blockers.extend([
        {
            "category": "required_canonical_artifact_missing",
            "stage": row["stage"],
            "label": row["label"],
            "path": row["path"],
        }
        for row in artifact_reports
        if row["required"] and not row["exists"]
    ])

    blockers.extend([
        {
            "category": "core_import_failed",
            "module": row["module"],
            "error": row["error"],
        }
        for row in core_reports
        if not row["ok"]
    ])

    blockers.extend([
        {
            "category": "wrapper_import_failed",
            "module": row["module"],
            "error": row["error"],
        }
        for row in wrapper_reports
        if not row["ok"]
    ])

    blockers.extend([
        {
            "category": "cli_help_failed",
            "module": row["module"],
            "returncode": row["returncode"],
            "error": row.get("error"),
            "output_head": row.get("output_head", []),
        }
        for row in cli_reports
        if not row["ok"]
    ])

    summary = {
        "adapter_type": "stage40d1_bounded_migrated_canonical_replay_runner",
        "artifact_type": "signalforge_stage40d1_bounded_migrated_canonical_replay",
        "contract": "stage40d1_bounded_migrated_canonical_replay",
        "is_ready": len(blockers) == 0,
        "closure_state": "bounded_migrated_canonical_replay_passed" if len(blockers) == 0 else "bounded_migrated_canonical_replay_blocked",
        "git_head": git_head["output"].strip(),
        "git_status_short": git_status["output"].splitlines(),
        "artifact_count": len(artifact_reports),
        "artifact_exists_count": sum(1 for row in artifact_reports if row["exists"]),
        "required_artifact_count": sum(1 for row in artifact_reports if row["required"]),
        "required_artifact_exists_count": sum(1 for row in artifact_reports if row["required"] and row["exists"]),
        "sample_file_count": sum(1 for row in artifact_reports if row.get("sample_path")),
        "core_module_count": len(core_reports),
        "core_import_ok_count": sum(1 for row in core_reports if row["ok"]),
        "wrapper_module_count": len(wrapper_reports),
        "wrapper_import_ok_count": sum(1 for row in wrapper_reports if row["ok"]),
        "cli_help_count": len(cli_reports),
        "cli_help_ok_count": sum(1 for row in cli_reports if row["ok"]),
        "production_blocker_count": len(blockers),
        "production_blockers": blockers,
        "artifact_reports": [
            {
                "stage": row["stage"],
                "label": row["label"],
                "path": row["path"],
                "required": row["required"],
                "exists": row["exists"],
                "size_bytes": row["size_bytes"],
                "jsonl_row_count": row["jsonl_row_count"],
                "sample_row_count": row["sample_row_count"],
                "sample_path": row["sample_path"],
                "head_sha256_1mb": row["head_sha256_1mb"],
            }
            for row in artifact_reports
        ],
        "paths": {
            "summary_path": "artifacts/stage40d1_bounded_migrated_canonical_replay/signalforge_stage40d1_bounded_migrated_canonical_replay_summary.json",
            "detail_path": "artifacts/stage40d1_bounded_migrated_canonical_replay/signalforge_stage40d1_bounded_migrated_canonical_replay_detail.json",
            "samples_dir": "artifacts/stage40d1_bounded_migrated_canonical_replay/samples",
        },
    }

    detail = {
        **summary,
        "core_reports": core_reports,
        "wrapper_reports": wrapper_reports,
        "cli_reports": cli_reports,
        "schema_reports": schema_reports,
    }

    (OUT / "signalforge_stage40d1_bounded_migrated_canonical_replay_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    (OUT / "signalforge_stage40d1_bounded_migrated_canonical_replay_detail.json").write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
