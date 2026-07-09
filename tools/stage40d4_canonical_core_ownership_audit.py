from __future__ import annotations

import ast
import json
import py_compile
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()
CANONICAL_ROOT = REPO / "data/canonical/signalforge_pipeline"
OUT = REPO / "artifacts/stage40d4_canonical_core_ownership_audit"

LEGACY_RULEBOOK = "src/signalforge/rulebooks/v3_2_2.py"

STAGES: list[dict[str, Any]] = [
    {
        "stage": "06_historical_decision_rows",
        "policy": "core_required",
        "stage_dir_globs": ["06_historical_decision_rows*"],
        "summary_globs": ["*historical_decision_rows*summary*.json"],
        "row_globs": ["*historical_decision_rows*.jsonl"],
        "allowed_adapters": ["historical_decision_rows_builder"],
        "wrappers": ["src/signalforge/backtesting/historical_decision_rows.py"],
        "core_modules": [
            "signalforge.engines.behavior.historical_decision_rows_core",
            "signalforge.engines.regime.historical_weekly_regime_index",
        ],
        "require_core_reference": True,
    },
    {
        "stage": "07_strategy_family_eligibility",
        "policy": "canonical_ready_existing_core",
        "stage_dir_globs": ["07_strategy_family_eligibility*"],
        "summary_globs": ["*strategy_family_eligibility*summary*.json"],
        "row_globs": ["*strategy_family_eligibility*.jsonl"],
        "allowed_adapters": [],
        "wrappers": [],
        "core_modules": [],
        "require_core_reference": False,
    },
    {
        "stage": "10_resolved_execution_rules_v21",
        "policy": "current_v21_core_source_required",
        "stage_dir_globs": ["10_resolved_execution_rules_v21*"],
        "summary_globs": ["*resolved_strategy_execution_rules_v21*summary*.json"],
        "row_globs": ["*resolved_strategy_execution_rules_v21*.jsonl"],
        "allowed_adapters": ["resolved_strategy_execution_rules_v21_builder"],
        "wrappers": [],
        "core_paths": [
            "src/signalforge/engines/strategy_selection/resolved_strategy_execution_rules_v21.py",
            "src/signalforge/options_execution/resolved_strategy_execution_rules_v21.py",
            "src/signalforge/options_execution/metric_driven_execution_overlay_v21.py",
            "src/signalforge/options_execution/option_contract_execution_features_v21.py",
        ],
        "core_modules": [],
        "require_core_reference": False,
    },
    {
        "stage": "11_execution_qualified_strategy_candidates",
        "policy": "current_v21_core_source_required",
        "stage_dir_globs": ["11_execution_qualified_strategy_candidates*"],
        "summary_globs": ["*candidate*summary*.json"],
        "row_globs": ["*candidate*.jsonl"],
        "allowed_adapters": [],
        "wrappers": [],
        "core_paths": [
            "src/signalforge/engines/strategy_selection/execution_qualified_historical_strategy_candidates_v21.py",
            "src/signalforge/engines/strategy_selection/repaired_historical_strategy_candidates_v13_v21.py",
        ],
        "core_modules": [],
        "require_core_reference": False,
    },
    {
        "stage": "12_term_structure_augmented_candidates",
        "policy": "core_required",
        "stage_dir_globs": ["12_term_structure_augmented_candidates*"],
        "summary_globs": ["*term_structure_augmented*summary*.json"],
        "row_globs": ["*term_structure_augmented*.jsonl"],
        "allowed_adapters": [
            "repaired_historical_strategy_candidates_v13_v21_term_structure_augmenter",
        ],
        "wrappers": ["tools/augment_repaired_candidates_with_term_structure.py"],
        "core_modules": [
            "signalforge.engines.strategy_selection.term_structure_candidate_augmentation",
        ],
        "require_core_reference": True,
    },
    {
        "stage": "15_leg_selection_candidate_input",
        "policy": "core_required_summary_optional",
        "stage_dir_globs": ["15_leg_selection_candidate_input*"],
        "summary_globs": ["*selector*candidate*summary*.json", "*candidate_input*summary*.json"],
        "row_globs": ["*primary_execution_qualified_strategy_candidates*.jsonl", "*candidate_input*.jsonl"],
        "allowed_adapters": [],
        "wrappers": ["tools/build_v13_v21_selector_candidate_input.py"],
        "core_modules": [
            "signalforge.engines.strategy_selection.selector_candidate_input",
        ],
        "require_core_reference": True,
    },
    {
        "stage": "16_leg_selection",
        "policy": "core_required",
        "stage_dir_globs": ["16_leg_selection*"],
        "summary_globs": ["*historical_strategy_leg_selection_rows*summary*.json"],
        "row_globs": ["*historical_strategy_leg_selection_rows*.jsonl"],
        "allowed_adapters": ["historical_strategy_leg_selection_rows_builder"],
        "wrappers": ["src/signalforge/backtesting/historical_strategy_leg_selection_rows_builder.py"],
        "core_modules": [
            "signalforge.engines.strategy_selection.leg_selection",
        ],
        "require_core_reference": True,
    },
    {
        "stage": "17_quote_outcomes",
        "policy": "deferred_historical_replay",
        "stage_dir_globs": ["17_quote_outcomes*"],
        "summary_globs": ["*quote_outcome*summary*.json"],
        "row_globs": ["*quote_outcome*.jsonl"],
        "allowed_adapters": ["historical_strategy_quote_outcome_rows_builder"],
        "wrappers": [],
        "core_modules": [],
        "require_core_reference": False,
    },
    {
        "stage": "18_walk_forward_expectancy",
        "policy": "core_required",
        "stage_dir_globs": ["18_walk_forward_expectancy*"],
        "summary_globs": ["*walk_forward_expectancy*summary*.json"],
        "row_globs": ["*walk_forward_expectancy*.jsonl"],
        "allowed_adapters": [
            "walk_forward_expectancy_availability_safe_builder",
            "walk_forward_expectancy_builder",
        ],
        "wrappers": [
            "src/signalforge/backtesting/walk_forward_expectancy_availability_safe_builder.py",
            "src/signalforge/backtesting/walk_forward_expectancy_builder.py",
        ],
        "core_modules": [
            "signalforge.engines.strategy_selection.expectancy_availability_safe",
            "signalforge.engines.strategy_selection.expectancy",
        ],
        "require_core_reference": True,
        "core_reference_mode": "at_least_one_wrapper_core_pair",
    },
    {
        "stage": "21_strategy_selection_pruned",
        "policy": "core_required",
        "stage_dir_globs": ["21_strategy_selection_pruned*"],
        "summary_globs": ["*historical_strategy_selection_rows*summary*.json", "*strategy_selection*summary*.json"],
        "row_globs": ["*historical_strategy_selection_rows*.jsonl"],
        "allowed_adapters": [
            "historical_strategy_selection_rows_builder",
            "historical_strategy_selection_cohort_risk_cli",
        ],
        "wrappers": [
            "src/signalforge/backtesting/historical_strategy_selection_rows_builder.py",
            "src/signalforge/backtesting/historical_strategy_selection_cohort_risk_cli.py",
        ],
        "core_modules": [
            "signalforge.engines.strategy_selection.selection_pipeline",
            "signalforge.engines.strategy_selection.selection_report",
            "signalforge.engines.strategy_selection.selector",
            "signalforge.engines.strategy_selection.rules",
            "signalforge.engines.strategy_selection.allocation",
            "signalforge.engines.strategy_selection.pruned_selection",
        ],
        "require_core_reference": True,
        "core_reference_mode": "any_wrapper_any_core",
    },
    {
        "stage": "22_selected_strategy_outcomes",
        "policy": "deferred_historical_replay",
        "stage_dir_globs": ["22_selected_strategy_outcomes*"],
        "summary_globs": ["*selected_strategy_outcome*summary*.json"],
        "row_globs": ["*selected_strategy_outcome*.jsonl"],
        "allowed_adapters": ["selected_strategy_outcome_rows_builder"],
        "wrappers": [],
        "core_modules": [],
        "require_core_reference": False,
    },
    {
        "stage": "23_selected_trade_sequence",
        "policy": "core_required",
        "stage_dir_globs": ["23_selected_trade_sequence*"],
        "summary_globs": ["*portfolio_selected_trade_sequence*summary*.json"],
        "row_globs": ["*portfolio_selected_trade_sequence*.jsonl"],
        "allowed_adapters": ["portfolio_selected_trade_sequence_builder"],
        "wrappers": ["src/signalforge/backtesting/portfolio_selected_trade_sequence.py"],
        "core_modules": [
            "signalforge.engines.portfolio_construction.selected_trade_sequence",
        ],
        "require_core_reference": True,
    },
    {
        "stage": "24_position_sizing",
        "policy": "core_required",
        "stage_dir_globs": ["24_position_sizing*"],
        "summary_globs": ["*portfolio_position_sizing_replay*summary*.json"],
        "row_globs": ["*portfolio_position_sizing_replay*.jsonl"],
        "allowed_adapters": ["portfolio_position_sizing_replay_builder"],
        "wrappers": ["src/signalforge/backtesting/portfolio_position_sizing_replay.py"],
        "core_modules": [
            "signalforge.engines.portfolio_construction.position_sizing",
        ],
        "require_core_reference": True,
    },
    {
        "stage": "24A_value_ranked_allocator",
        "policy": "core_required",
        "stage_dir_globs": ["24A_value_ranked_allocator*"],
        "summary_globs": ["*portfolio_value_ranked_allocator_v2_1*summary*.json"],
        "row_globs": [
            "*portfolio_value_ranked_allocator_v2_1_position_sizing_replay*.jsonl",
            "*portfolio_value_ranked_allocator_v2_1_equity_curve*.jsonl",
        ],
        "allowed_adapters": ["portfolio_value_ranked_allocator_v2_1_builder"],
        "wrappers": [
            "src/signalforge/backtesting/portfolio_value_ranked_allocator_v2.py",
            "src/signalforge/backtesting/portfolio_value_ranked_allocator_v2_1_cli.py",
        ],
        "core_modules": [
            "signalforge.engines.portfolio_construction.value_ranked_allocator",
            "signalforge.engines.portfolio_construction.value_ranked_allocator_v2",
        ],
        "require_core_reference": True,
        "core_reference_mode": "any_wrapper_any_core",
    },
    {
        "stage": "25_equity_reconstruction",
        "policy": "deferred_backtesting_accounting",
        "stage_dir_globs": ["25_equity_reconstruction*", "25A_equity_reconstruction*"],
        "summary_globs": ["*equity_reconstruction*summary*.json"],
        "row_globs": ["*portfolio_equity_curve*.jsonl"],
        "allowed_adapters": ["portfolio_equity_reconstruction_builder"],
        "wrappers": [],
        "core_modules": [],
        "require_core_reference": False,
    },
]


def rel(path: Path) -> str:
    try:
        return path.relative_to(REPO).as_posix()
    except Exception:
        return path.as_posix()


def module_to_path(module: str) -> Path:
    return REPO / "src" / Path(*module.split(".")).with_suffix(".py")


def py_ok(path: Path) -> tuple[bool, str | None]:
    try:
        py_compile.compile(str(path), doraise=True)
        return True, None
    except Exception as exc:
        return False, repr(exc)


def ast_ok(path: Path) -> tuple[bool, str | None]:
    try:
        ast.parse(path.read_text(encoding="utf-8"))
        return True, None
    except Exception as exc:
        return False, repr(exc)


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        return value if isinstance(value, dict) else None
    except Exception:
        return None


def count_jsonl(path: Path) -> int:
    try:
        count = 0
        with path.open("r", encoding="utf-8-sig") as handle:
            for line in handle:
                if line.strip():
                    count += 1
        return count
    except Exception:
        return -1


def find_stage_dirs(globs: list[str]) -> list[Path]:
    dirs: list[Path] = []

    for pattern in globs:
        dirs.extend([p for p in CANONICAL_ROOT.glob(pattern) if p.is_dir()])

    return sorted(set(dirs), key=lambda p: p.as_posix())


def find_files(stage_dirs: list[Path], globs: list[str]) -> list[Path]:
    files: list[Path] = []

    for directory in stage_dirs:
        for pattern in globs:
            files.extend([p for p in directory.rglob(pattern) if p.is_file()])

    return sorted(set(files), key=lambda p: p.as_posix())


def inspect_summary(path: Path) -> dict[str, Any]:
    value = read_json(path) or {}

    return {
        "path": rel(path),
        "adapter_type": value.get("adapter_type"),
        "artifact_type": value.get("artifact_type"),
        "contract": value.get("contract"),
        "is_ready": value.get("is_ready"),
        "blocker_count": value.get("blocker_count"),
        "blockers": value.get("blockers"),
    }


def inspect_rows(path: Path) -> dict[str, Any]:
    return {
        "path": rel(path),
        "row_count": count_jsonl(path),
        "size_bytes": path.stat().st_size,
    }


def source_contains_core_reference(wrapper_path: Path, core_modules: list[str]) -> dict[str, Any]:
    text = wrapper_path.read_text(encoding="utf-8", errors="replace")

    hits = []

    for module in core_modules:
        module_tail = module.rsplit(".", 1)[-1]
        module_path_hint = module.replace(".", "/")

        if module in text or module_tail in text or module_path_hint in text:
            hits.append(module)

    return {
        "wrapper_path": rel(wrapper_path),
        "core_reference_count": len(hits),
        "core_reference_hits": hits,
        "has_core_reference": len(hits) > 0,
    }


def inspect_python_path(path_text: str) -> dict[str, Any]:
    path = REPO / path_text
    exists = path.exists()
    report = {
        "path": path_text,
        "exists": exists,
        "ast_ok": None,
        "compile_ok": None,
        "error": None,
    }

    if exists and path.suffix == ".py":
        ast_ready, ast_error = ast_ok(path)
        compile_ready, compile_error = py_ok(path)
        report["ast_ok"] = ast_ready
        report["compile_ok"] = compile_ready
        report["error"] = ast_error or compile_error

    return report


def legacy_reference_count() -> dict[str, Any]:
    search_roots = [
        CANONICAL_ROOT,
        REPO / "src/signalforge",
        REPO / "tools",
    ]

    hits = []

    needles = [
        "rulebooks/v3_2_2",
        "rulebooks.v3_2_2",
        "src/signalforge/rulebooks/v3_2_2.py",
    ]

    for root in search_roots:
        if not root.exists():
            continue

        for path in root.rglob("*"):
            if not path.is_file():
                continue

            if path.suffix.lower() not in {".py", ".json", ".jsonl", ".md", ".txt"}:
                continue

            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue

            found = [needle for needle in needles if needle in text.replace("\\", "/") or needle in text]

            if found:
                hits.append({
                    "path": rel(path),
                    "matched_needles": found,
                })

    return {
        "legacy_rulebook": LEGACY_RULEBOOK,
        "reference_count": len(hits),
        "hits": hits[:100],
    }


def inspect_stage(config: dict[str, Any]) -> dict[str, Any]:
    stage = config["stage"]
    policy = config["policy"]

    stage_dirs = find_stage_dirs(config["stage_dir_globs"])
    summary_files = find_files(stage_dirs, config["summary_globs"])
    row_files = find_files(stage_dirs, config["row_globs"])

    summaries = [inspect_summary(path) for path in summary_files]
    rows = [inspect_rows(path) for path in row_files]

    blockers: list[str] = []
    warnings: list[str] = []

    if not stage_dirs:
        blockers.append("missing_canonical_stage_dir")

    if not row_files:
        blockers.append("missing_canonical_rows")

    summary_optional = policy.endswith("summary_optional")

    if not summary_files and not summary_optional:
        blockers.append("missing_canonical_summary")

    for summary in summaries:
        if summary.get("is_ready") is not True:
            blockers.append(f"summary_not_ready:{summary['path']}")

        blocker_count = summary.get("blocker_count")
        if blocker_count not in (None, 0, "0"):
            blockers.append(f"summary_has_blockers:{summary['path']}:{blocker_count}")

        allowed = config.get("allowed_adapters") or []
        adapter = summary.get("adapter_type")
        if allowed and adapter not in allowed:
            warnings.append(f"unexpected_adapter:{adapter}:{summary['path']}")

    wrapper_reports = []
    core_reports = []
    reference_reports = []

    for wrapper in config.get("wrappers", []):
        wrapper_report = inspect_python_path(wrapper)
        wrapper_reports.append(wrapper_report)

        if not wrapper_report["exists"]:
            blockers.append(f"missing_wrapper:{wrapper}")
        elif wrapper_report.get("compile_ok") is not True:
            blockers.append(f"wrapper_compile_failed:{wrapper}")

    core_paths = list(config.get("core_paths", []))

    for module in config.get("core_modules", []):
        module_path = module_to_path(module)
        core_paths.append(rel(module_path))

    for core_path in sorted(set(core_paths)):
        core_report = inspect_python_path(core_path)
        core_reports.append(core_report)

        if not core_report["exists"]:
            blockers.append(f"missing_core_source:{core_path}")
        elif core_report.get("compile_ok") is not True:
            blockers.append(f"core_compile_failed:{core_path}")

    if config.get("require_core_reference"):
        wrappers = [REPO / wrapper for wrapper in config.get("wrappers", []) if (REPO / wrapper).exists()]
        core_modules = config.get("core_modules", [])

        for wrapper_path in wrappers:
            reference_reports.append(source_contains_core_reference(wrapper_path, core_modules))

        mode = config.get("core_reference_mode", "all_wrappers_any_core")

        if mode == "any_wrapper_any_core":
            if not any(r["has_core_reference"] for r in reference_reports):
                blockers.append("no_wrapper_references_any_expected_core")
        elif mode == "at_least_one_wrapper_core_pair":
            if not any(r["has_core_reference"] for r in reference_reports):
                blockers.append("no_wrapper_references_any_expected_core")
        else:
            for report in reference_reports:
                if not report["has_core_reference"]:
                    blockers.append(f"wrapper_missing_core_reference:{report['wrapper_path']}")

    is_deferred = policy.startswith("deferred_")

    ownership_state = (
        "deferred_not_core_required"
        if is_deferred
        else "canonical_core_owned"
        if not blockers
        else "canonical_core_ownership_blocked"
    )

    return {
        "stage": stage,
        "policy": policy,
        "ownership_state": ownership_state,
        "is_ready": len(blockers) == 0,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "warning_count": len(warnings),
        "warnings": warnings,
        "stage_dirs": [rel(path) for path in stage_dirs],
        "summary_count": len(summary_files),
        "row_file_count": len(row_files),
        "summaries": summaries,
        "rows": rows,
        "wrapper_reports": wrapper_reports,
        "core_reports": core_reports,
        "core_reference_reports": reference_reports,
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    if not CANONICAL_ROOT.exists():
        raise FileNotFoundError(CANONICAL_ROOT)

    stage_reports = [inspect_stage(config) for config in STAGES]

    legacy = legacy_reference_count()

    production_stage_reports = [
        report for report in stage_reports
        if not report["policy"].startswith("deferred_")
    ]

    deferred_stage_reports = [
        report for report in stage_reports
        if report["policy"].startswith("deferred_")
    ]

    production_blockers = [
        {
            "stage": report["stage"],
            "blockers": report["blockers"],
        }
        for report in production_stage_reports
        if report["blockers"]
    ]

    deferred_blockers = [
        {
            "stage": report["stage"],
            "blockers": report["blockers"],
        }
        for report in deferred_stage_reports
        if report["blockers"]
    ]

    blockers: list[str] = []

    if production_blockers:
        blockers.append("production_stage_core_ownership_blockers")

    if legacy["reference_count"] > 0:
        blockers.append("legacy_v3_2_2_rulebook_references_found")

    summary = {
        "adapter_type": "stage40d4_canonical_core_ownership_auditor",
        "artifact_type": "signalforge_stage40d4_canonical_core_ownership_audit",
        "contract": "stage40d4_canonical_core_ownership_audit",
        "canonical_root": rel(CANONICAL_ROOT),
        "is_ready": len(blockers) == 0,
        "closure_state": "canonical_core_ownership_verified" if len(blockers) == 0 else "canonical_core_ownership_blocked",
        "stage_count": len(stage_reports),
        "production_stage_count": len(production_stage_reports),
        "production_ready_stage_count": sum(1 for report in production_stage_reports if report["is_ready"]),
        "deferred_stage_count": len(deferred_stage_reports),
        "deferred_ready_stage_count": sum(1 for report in deferred_stage_reports if report["is_ready"]),
        "production_blocker_count": len(production_blockers),
        "deferred_blocker_count": len(deferred_blockers),
        "blocker_count": len(blockers),
        "blockers": blockers,
        "production_blockers": production_blockers,
        "deferred_blockers": deferred_blockers,
        "legacy_rulebook_audit": legacy,
        "stage_reports": stage_reports,
        "paths": {
            "summary_path": "artifacts/stage40d4_canonical_core_ownership_audit/signalforge_stage40d4_canonical_core_ownership_audit_summary.json",
            "detail_path": "artifacts/stage40d4_canonical_core_ownership_audit/signalforge_stage40d4_canonical_core_ownership_audit_detail.json",
        },
    }

    detail = dict(summary)

    (OUT / "signalforge_stage40d4_canonical_core_ownership_audit_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    (OUT / "signalforge_stage40d4_canonical_core_ownership_audit_detail.json").write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
