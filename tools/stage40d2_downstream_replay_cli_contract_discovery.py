from __future__ import annotations

import ast
import json
import re
import subprocess
from pathlib import Path
from typing import Any


REPO = Path(".").resolve()
OUT = REPO / "artifacts/stage40d2_downstream_replay_cli_contract_discovery"

SEARCH_ROOTS = [
    REPO / "src/signalforge/backtesting",
    REPO / "src/signalforge/engines/strategy_selection",
    REPO / "src/signalforge/engines/portfolio_construction",
    REPO / "src/signalforge/options_execution",
    REPO / "tools",
]

TARGET_STAGE_TERMS = {
    "16_leg_selection": [
        "leg_selection",
        "historical_strategy_leg_selection",
    ],
    "18_expectancy": [
        "expectancy",
        "walk_forward_expectancy",
    ],
    "21_strategy_selection": [
        "historical_strategy_selection",
        "strategy_selection",
        "cohort_risk",
        "pruned_selection",
    ],
    "23_selected_trade_sequence": [
        "selected_trade_sequence",
        "portfolio_selected_trade_sequence",
    ],
    "24_position_sizing": [
        "position_sizing",
        "portfolio_position_sizing",
    ],
    "24A_value_ranked_allocator": [
        "value_ranked_allocator",
        "portfolio_value_ranked_allocator",
    ],
}

INPUT_ARTIFACT_TERMS = {
    "stage15_selector_candidate_input": [
        "v13_v21_primary_execution_qualified_strategy_candidates",
        "selector_candidate_input",
    ],
    "stage12_term_structure_augmented": [
        "term_structure_augmented",
        "repaired_execution_qualified_historical_strategy_candidates_v13_v21_term_structure_augmented",
    ],
    "stage10_resolved_execution_rules_v21": [
        "resolved_strategy_execution_rules_v21",
    ],
    "stage10a_metric_overlay_v21": [
        "metric_driven_execution_overlay_v21",
    ],
    "stage11_execution_qualified_candidates": [
        "execution_qualified_historical_strategy_candidates",
        "repaired_execution_qualified_historical_strategy_candidates_v13_v21",
    ],
    "options_execution_features_v21": [
        "option_contract_execution_features_v21",
    ],
    "contract_outcomes": [
        "contract_outcome",
        "contract_outcomes",
    ],
    "option_chain_or_contract_rows": [
        "option_contract",
        "option_chain",
        "options",
    ],
    "selected_trade_sequence": [
        "selected_trade_sequence",
        "portfolio_selected_trade_sequence",
    ],
    "position_sizing_replay": [
        "position_sizing_replay",
        "portfolio_position_sizing_replay",
    ],
    "value_ranked_allocator": [
        "value_ranked_allocator",
    ],
}


def rel(path: Path) -> str:
    return path.relative_to(REPO).as_posix()


def safe_read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="ignore")
    except Exception:
        return ""


def module_name_from_path(path: Path) -> str:
    r = rel(path).replace("/", ".").removesuffix(".py")

    if r.startswith("src."):
        return r

    return r


def alt_module_name_from_path(path: Path) -> str | None:
    r = rel(path)

    if r.startswith("src/signalforge/"):
        return r.replace("src/", "").replace("/", ".").removesuffix(".py")

    return None


def should_skip(path: Path) -> bool:
    if set(path.parts) & {".git", ".venv", "venv", "__pycache__", "artifacts"}:
        return True

    if path.name.startswith("stage40d2"):
        return True

    return False


def classify_stage(path: Path, text: str) -> list[str]:
    lowered = f"{rel(path)}\n{text}".lower()
    stages = []

    for stage, terms in TARGET_STAGE_TERMS.items():
        if any(term in lowered for term in terms):
            stages.append(stage)

    return stages


def function_names(path: Path) -> list[str]:
    if path.suffix.lower() != ".py":
        return []

    try:
        tree = ast.parse(safe_read(path), filename=str(path))
    except SyntaxError:
        return []

    return [
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]


def discover_candidate_files() -> list[dict[str, Any]]:
    rows = []

    for root in SEARCH_ROOTS:
        if not root.exists():
            continue

        for path in root.rglob("*.py"):
            if should_skip(path):
                continue

            text = safe_read(path)
            lowered = text.lower()
            stages = classify_stage(path, text)

            if not stages:
                continue

            has_argparse = "argparse" in lowered or "build_parser" in lowered
            has_main = "if __name__" in lowered or re.search(r"\bdef\s+main\s*\(", text) is not None
            funcs = function_names(path)

            score = (
                len(stages) * 10
                + (10 if has_argparse else 0)
                + (8 if has_main else 0)
                + len(funcs)
                + (4 if path.name.endswith("_cli.py") else 0)
            )

            rows.append({
                "path": rel(path),
                "module_src": module_name_from_path(path),
                "module_signalforge": alt_module_name_from_path(path),
                "stages": stages,
                "score": score,
                "has_argparse": has_argparse,
                "has_main": has_main,
                "function_count": len(funcs),
                "functions": funcs,
                "size_bytes": path.stat().st_size,
            })

    return sorted(rows, key=lambda r: (-r["score"], r["path"]))


def run_help(module_name: str) -> dict[str, Any]:
    cmd = ["python", "-m", module_name, "--help"]

    try:
        proc = subprocess.run(
            cmd,
            cwd=REPO,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=45,
        )

        output = proc.stdout or ""
        flags = sorted(set(re.findall(r"(?<!\w)--[a-zA-Z0-9][a-zA-Z0-9_-]*", output)))

        return {
            "module": module_name,
            "cmd": " ".join(cmd),
            "returncode": proc.returncode,
            "ok": proc.returncode == 0 and "usage:" in output.lower(),
            "has_usage": "usage:" in output.lower(),
            "flag_count": len(flags),
            "flags": flags,
            "output_head": output.splitlines()[:80],
        }

    except Exception as exc:
        return {
            "module": module_name,
            "cmd": " ".join(cmd),
            "returncode": None,
            "ok": False,
            "has_usage": False,
            "flag_count": 0,
            "flags": [],
            "error": repr(exc),
            "output_head": [],
        }


def discover_help_contracts(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    reports = []

    for row in candidates:
        module_names = [row["module_src"]]

        if row["module_signalforge"]:
            module_names.append(row["module_signalforge"])

        seen = set()

        for module_name in module_names:
            if module_name in seen:
                continue

            seen.add(module_name)

            help_report = run_help(module_name)

            reports.append({
                "candidate_path": row["path"],
                "candidate_stages": row["stages"],
                "candidate_score": row["score"],
                "candidate_has_argparse": row["has_argparse"],
                "candidate_has_main": row["has_main"],
                **help_report,
            })

    return sorted(
        reports,
        key=lambda r: (
            not r["ok"],
            -r["flag_count"],
            -r["candidate_score"],
            r["module"],
        ),
    )


def discover_artifact_inputs() -> list[dict[str, Any]]:
    artifact_root = REPO / "artifacts"
    rows = []

    if not artifact_root.exists():
        return rows

    for path in artifact_root.rglob("*"):
        if not path.is_file():
            continue

        r = rel(path)
        lowered = r.lower()

        roles = []

        for role, terms in INPUT_ARTIFACT_TERMS.items():
            if any(term in lowered for term in terms):
                roles.append(role)

        if not roles:
            continue

        if path.suffix.lower() not in {".json", ".jsonl", ".csv"}:
            continue

        rows.append({
            "path": r,
            "roles": roles,
            "suffix": path.suffix,
            "size_bytes": path.stat().st_size,
        })

    return sorted(
        rows,
        key=lambda r: (
            min(INPUT_ARTIFACT_TERMS.keys()).lower() if not r["roles"] else r["roles"][0],
            r["path"],
        ),
    )


def best_help_by_stage(help_reports: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}

    for stage in TARGET_STAGE_TERMS:
        rows = [
            r for r in help_reports
            if stage in r["candidate_stages"] and r["ok"]
        ]

        out[stage] = rows[:8]

    return out


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    candidates = discover_candidate_files()
    help_reports = discover_help_contracts(candidates)
    artifacts = discover_artifact_inputs()
    stage_help = best_help_by_stage(help_reports)

    stages_with_help = [
        stage for stage, rows in stage_help.items()
        if rows
    ]

    unresolved_stages = [
        stage for stage in TARGET_STAGE_TERMS
        if not stage_help.get(stage)
    ]

    summary = {
        "adapter_type": "stage40d2_downstream_replay_cli_contract_discoverer",
        "artifact_type": "signalforge_stage40d2_downstream_replay_cli_contract_discovery",
        "contract": "stage40d2_downstream_replay_cli_contract_discovery",
        "is_ready": len(stages_with_help) > 0,
        "closure_state": "downstream_replay_cli_contracts_discovered" if stages_with_help else "no_downstream_replay_cli_contracts_found",
        "candidate_file_count": len(candidates),
        "help_report_count": len(help_reports),
        "help_ok_count": sum(1 for row in help_reports if row["ok"]),
        "stage_count": len(TARGET_STAGE_TERMS),
        "stages_with_help_count": len(stages_with_help),
        "unresolved_stage_count": len(unresolved_stages),
        "stages_with_help": stages_with_help,
        "unresolved_stages": unresolved_stages,
        "artifact_input_candidate_count": len(artifacts),
        "top_candidate_files": candidates[:75],
        "top_help_reports": help_reports[:100],
        "best_help_by_stage": {
            stage: [
                {
                    "module": row["module"],
                    "candidate_path": row["candidate_path"],
                    "flag_count": row["flag_count"],
                    "flags": row["flags"],
                    "output_head": row["output_head"][:35],
                }
                for row in rows
            ]
            for stage, rows in stage_help.items()
        },
        "top_artifact_inputs": artifacts[:200],
        "paths": {
            "summary_path": "artifacts/stage40d2_downstream_replay_cli_contract_discovery/signalforge_stage40d2_downstream_replay_cli_contract_discovery_summary.json",
            "detail_path": "artifacts/stage40d2_downstream_replay_cli_contract_discovery/signalforge_stage40d2_downstream_replay_cli_contract_discovery_detail.json",
        },
    }

    detail = {
        **summary,
        "candidate_files": candidates,
        "help_reports": help_reports,
        "artifact_inputs": artifacts,
    }

    (OUT / "signalforge_stage40d2_downstream_replay_cli_contract_discovery_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    (OUT / "signalforge_stage40d2_downstream_replay_cli_contract_discovery_detail.json").write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if summary["is_ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
