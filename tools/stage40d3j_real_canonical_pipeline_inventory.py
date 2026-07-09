from __future__ import annotations

import json
from pathlib import Path
from typing import Any


ROOT = Path("data/canonical/signalforge_pipeline")
OUT = Path("artifacts/stage40d3j_real_canonical_pipeline_inventory")

EXPECTED = {
    "06_historical_decision_rows": [
        "*historical_decision_rows*.jsonl",
        "*historical_decision_rows*summary*.json",
    ],
    "07_strategy_family_eligibility": [
        "*strategy_family_eligibility*.jsonl",
        "*strategy_family_eligibility*summary*.json",
    ],
    "10_resolved_execution_rules_v21": [
        "*resolved_strategy_execution_rules_v21*.jsonl",
        "*resolved_strategy_execution_rules_v21*summary*.json",
    ],
    "11_execution_qualified_strategy_candidates": [
        "*strategy_candidates*.jsonl",
        "*candidate*summary*.json",
    ],
    "12_term_structure_augmented_candidates": [
        "*term_structure_augmented*.jsonl",
        "*term_structure_augmented*summary*.json",
    ],
    "15_leg_selection_candidate_input": [
        "*primary_execution_qualified_strategy_candidates*.jsonl",
        "*selector*candidate*.jsonl",
        "*candidate_input*.jsonl",
    ],
    "16_leg_selection": [
        "*historical_strategy_leg_selection_rows*.jsonl",
        "*historical_strategy_leg_selection_rows*summary*.json",
    ],
    "17_quote_outcomes": [
        "*quote_outcome*.jsonl",
        "*quote_outcome*summary*.json",
    ],
    "18_walk_forward_expectancy": [
        "*walk_forward_expectancy*.jsonl",
        "*walk_forward_expectancy*summary*.json",
    ],
    "21_strategy_selection_pruned": [
        "*historical_strategy_selection*.jsonl",
        "*strategy_selection*summary*.json",
    ],
    "22_selected_strategy_outcomes": [
        "*selected_strategy_outcome*.jsonl",
        "*selected_strategy_outcome*summary*.json",
    ],
    "23_selected_trade_sequence": [
        "*portfolio_selected_trade_sequence*.jsonl",
        "*portfolio_selected_trade_sequence*summary*.json",
    ],
    "24_position_sizing": [
        "*portfolio_position_sizing_replay*.jsonl",
        "*portfolio_position_sizing_replay*summary*.json",
    ],
    "24A_value_ranked_allocator": [
        "*value_ranked_allocator*.jsonl",
        "*value_ranked_allocator*summary*.json",
        "*position_sizing_replay*.jsonl",
    ],
    "25_equity_reconstruction": [
        "*portfolio_equity*.jsonl",
        "*equity_reconstruction*summary*.json",
    ],
}


def count_jsonl(path: Path, limit: int | None = None) -> int:
    count = 0

    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            for line in handle:
                if line.strip():
                    count += 1
                    if limit is not None and count >= limit:
                        break
    except Exception:
        return -1

    return count


def read_summary(path: Path) -> dict[str, Any] | None:
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            value = json.load(handle)

        if isinstance(value, dict):
            return value

    except Exception:
        return None

    return None


def rel(path: Path) -> str:
    return path.as_posix()


def inspect_file(path: Path) -> dict[str, Any]:
    report = {
        "name": path.name,
        "path": rel(path),
        "size_bytes": path.stat().st_size,
        "suffix": path.suffix,
        "jsonl_row_count": None,
        "summary_is_ready": None,
        "summary_blocker_count": None,
        "summary_artifact_type": None,
        "summary_adapter_type": None,
        "summary_contract": None,
    }

    if path.suffix.lower() == ".jsonl":
        report["jsonl_row_count"] = count_jsonl(path)

    if path.suffix.lower() == ".json":
        summary = read_summary(path)

        if summary:
            report["summary_is_ready"] = summary.get("is_ready")
            report["summary_blocker_count"] = summary.get("blocker_count")
            report["summary_artifact_type"] = summary.get("artifact_type")
            report["summary_adapter_type"] = summary.get("adapter_type")
            report["summary_contract"] = summary.get("contract")

    return report


def find_stage_dirs(stage_key: str) -> list[Path]:
    stage_num = stage_key.split("_", 1)[0].lower()
    stage_hint = stage_key.split("_", 1)[1].lower() if "_" in stage_key else stage_key.lower()

    dirs = []

    for path in ROOT.rglob("*"):
        if not path.is_dir():
            continue

        name = path.name.lower()
        full = path.as_posix().lower()

        if name.startswith(stage_num) or stage_hint in full:
            dirs.append(path)

    return sorted(set(dirs), key=lambda p: p.as_posix())


def inspect_stage(stage_key: str, patterns: list[str]) -> dict[str, Any]:
    stage_dirs = find_stage_dirs(stage_key)
    matched_files = []

    for directory in stage_dirs:
        for pattern in patterns:
            matched_files.extend(directory.rglob(pattern))

    matched_files = sorted(set([p for p in matched_files if p.is_file()]), key=lambda p: p.as_posix())

    file_reports = [inspect_file(path) for path in matched_files]

    jsonl_files = [r for r in file_reports if r["suffix"].lower() == ".jsonl"]
    summary_files = [r for r in file_reports if r["suffix"].lower() == ".json"]

    ready_summary_count = sum(1 for r in summary_files if r.get("summary_is_ready") is True)
    blocker_summary_count = sum(1 for r in summary_files if r.get("summary_blocker_count") not in (None, 0, "0"))

    return {
        "stage": stage_key,
        "stage_dir_count": len(stage_dirs),
        "stage_dirs": [rel(path) for path in stage_dirs],
        "matched_file_count": len(file_reports),
        "jsonl_file_count": len(jsonl_files),
        "summary_file_count": len(summary_files),
        "ready_summary_count": ready_summary_count,
        "blocker_summary_count": blocker_summary_count,
        "is_present": len(file_reports) > 0,
        "file_reports": file_reports,
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)

    if not ROOT.exists():
        raise FileNotFoundError(ROOT)

    stage_reports = [inspect_stage(stage, patterns) for stage, patterns in EXPECTED.items()]

    missing = [r["stage"] for r in stage_reports if not r["is_present"]]
    blocker_stages = [r["stage"] for r in stage_reports if r["blocker_summary_count"] > 0]

    summary = {
        "adapter_type": "stage40d3j_real_canonical_pipeline_inventory",
        "artifact_type": "signalforge_stage40d3j_real_canonical_pipeline_inventory",
        "contract": "stage40d3j_real_canonical_pipeline_inventory",
        "canonical_root": rel(ROOT),
        "is_ready": len(missing) == 0 and len(blocker_stages) == 0,
        "closure_state": "real_canonical_pipeline_inventory_complete" if len(missing) == 0 else "real_canonical_pipeline_inventory_has_missing_stages",
        "expected_stage_count": len(EXPECTED),
        "present_stage_count": len([r for r in stage_reports if r["is_present"]]),
        "missing_stage_count": len(missing),
        "missing_stages": missing,
        "blocker_stage_count": len(blocker_stages),
        "blocker_stages": blocker_stages,
        "stage_reports": stage_reports,
        "paths": {
            "summary_path": "artifacts/stage40d3j_real_canonical_pipeline_inventory/signalforge_stage40d3j_real_canonical_pipeline_inventory_summary.json",
            "detail_path": "artifacts/stage40d3j_real_canonical_pipeline_inventory/signalforge_stage40d3j_real_canonical_pipeline_inventory_detail.json",
        },
    }

    detail = dict(summary)

    (OUT / "signalforge_stage40d3j_real_canonical_pipeline_inventory_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    (OUT / "signalforge_stage40d3j_real_canonical_pipeline_inventory_detail.json").write_text(
        json.dumps(detail, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2, sort_keys=True))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
