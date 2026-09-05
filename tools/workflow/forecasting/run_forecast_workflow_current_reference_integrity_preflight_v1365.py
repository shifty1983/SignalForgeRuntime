
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.365"

WORKFLOW_FILES = [
    "README.md",
    "DECISIONS.md",
    "signalforge_current_workflow.json",
    "signalforge_current_stage_status.json",
    "signalforge_current_provenance_manifest.json",
    "CURRENT_WORKFLOW.lock.json",
]

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_workflow_current_reference_integrity_preflight_v1365"
)

# These are not all "bad references". The preflight classifies them for the
# reclosure patch:
# - old closure/current-scope claims must be superseded
# - old source paths may remain only as provenance/history
PATTERNS = [
    {
        "id": "old_historical_closure_v1329",
        "pattern": "04_forecast_historical_v148_materialization_workflow_closure_v1329",
        "classification": "MUST_SUPERSEDE_AS_CURRENT_CLOSURE",
    },
    {
        "id": "old_v1256_authority",
        "pattern": "04_v148_full_history_materialization_design_wide_v1256",
        "classification": "PROVENANCE_ONLY_AFTER_RECLOSURE",
    },
    {
        "id": "old_v1220_targets",
        "pattern": "04_full_physical_surface_targets_v1220",
        "classification": "PROVENANCE_REFERENCE_ONLY_NOT_CURRENT_TARGET_AUTHORITY",
    },
    {
        "id": "accepted_v1314_targets",
        "pattern": "04_physical_surface_semantic_closure_v1314",
        "classification": "CURRENT_ACCEPTED_PHYSICAL_TARGET_AUTHORITY",
    },
    {
        "id": "corrected_v1358_authority",
        "pattern": "04_v1256_corrected_current_scope_date_authority_v1358",
        "classification": "EXPECTED_NEW_CURRENT_DATE_AUTHORITY",
    },
    {
        "id": "canonical_v1268_materialization",
        "pattern": "04_v148_native_horizon_ramp_full_materialization_v1268",
        "classification": "EXPECTED_CURRENT_CANONICAL_MATERIALIZATION_ROOT",
    },
    {
        "id": "old_terminal_july10",
        "pattern": "2026-07-10",
        "classification": "CONTEXT_REVIEW_OLD_HISTORICAL_SCOPE_OR_VALID_PROVENANCE_CONTROL",
    },
    {
        "id": "corrected_terminal_aug21",
        "pattern": "2026-08-21",
        "classification": "EXPECTED_NEW_REQUIRED_DATE_TERMINAL",
    },
    {
        "id": "physical_all_date_aug27",
        "pattern": "2026-08-27",
        "classification": "EXPECTED_PHYSICAL_ALL_DATE_TERMINAL_OR_RIGHT_CENSOR_PROVENANCE",
    },
    {
        "id": "old_required_count_1282",
        "pattern": "1282",
        "classification": "CONTEXT_REVIEW_OLD_SCOPE_OR_VALID_PROVENANCE",
    },
    {
        "id": "corrected_required_count_1313",
        "pattern": "1313",
        "classification": "EXPECTED_NEW_REQUIRED_DATE_COUNT",
    },
]


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def line_hits(text: str, needle: str) -> list[dict[str, Any]]:
    hits = []

    for line_no, line in enumerate(text.splitlines(), 1):
        if needle in line:
            hits.append(
                {
                    "line": line_no,
                    "text": line.strip(),
                }
            )

    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    workflow_root = repo / "workflow/current"

    if not workflow_root.is_dir():
        raise RuntimeError(
            f"workflow/current missing: {workflow_root}"
        )

    file_results = {}
    missing_files = []

    for name in WORKFLOW_FILES:
        path = workflow_root / name

        if not path.is_file():
            missing_files.append(name)
            continue

        text = path.read_text(
            encoding="utf-8-sig",
            errors="replace",
        )

        patterns = {}

        for rec in PATTERNS:
            hits = line_hits(
                text,
                rec["pattern"],
            )

            if hits:
                patterns[rec["id"]] = {
                    "classification":
                        rec["classification"],
                    "pattern":
                        rec["pattern"],
                    "hit_count":
                        len(hits),
                    "hits":
                        hits,
                }

        file_results[name] = {
            "path": str(path),
            "patterns": patterns,
        }

    aggregate = {}

    for rec in PATTERNS:
        aggregate[rec["id"]] = {
            "classification":
                rec["classification"],
            "pattern":
                rec["pattern"],
            "files":
                [],
            "total_hit_count":
                0,
        }

    for name, data in file_results.items():
        for pid, pdata in data["patterns"].items():
            aggregate[pid]["files"].append(name)
            aggregate[pid]["total_hit_count"] += pdata["hit_count"]

    # This is a read-only inventory, not a closure validator. It is expected
    # to find stale current references before we reclose.
    current_reclosure_needs = []

    if aggregate["old_historical_closure_v1329"]["total_hit_count"]:
        current_reclosure_needs.append(
            "supersede_v1329_as_current_historical_materialization_closure"
        )

    if not aggregate["accepted_v1314_targets"]["total_hit_count"]:
        current_reclosure_needs.append(
            "ensure_v1314_physical_target_authority_is_referenced"
        )

    if not aggregate["corrected_v1358_authority"]["total_hit_count"]:
        current_reclosure_needs.append(
            "add_v1358_corrected_date_authority_as_current_historical_scope"
        )

    if not aggregate["canonical_v1268_materialization"]["total_hit_count"]:
        current_reclosure_needs.append(
            "ensure_v1268_canonical_materialization_root_is_referenced"
        )

    if aggregate["old_required_count_1282"]["total_hit_count"]:
        current_reclosure_needs.append(
            "review_each_1282_reference_keep_only_as_prior_scope_provenance"
        )

    if aggregate["old_terminal_july10"]["total_hit_count"]:
        current_reclosure_needs.append(
            "review_each_july10_reference_keep_only_as_prior_scope_or_frozen_control_provenance"
        )

    if not aggregate["corrected_required_count_1313"]["total_hit_count"]:
        current_reclosure_needs.append(
            "add_1313_current_required_date_count"
        )

    if not aggregate["corrected_terminal_aug21"]["total_hit_count"]:
        current_reclosure_needs.append(
            "add_aug21_current_required_date_terminal"
        )

    result = {
        "artifact_type":
            "signalforge_forecast_workflow_current_reference_integrity_preflight",
        "runtime_version":
            VERSION,
        "is_ready":
            not missing_files,
        "decision":
            (
                "FORECAST_WORKFLOW_CURRENT_REFERENCE_INVENTORY_READY_FOR_POST_MATERIALIZATION_RECLOSURE"
                if not missing_files
                else "FORECAST_WORKFLOW_CURRENT_REFERENCE_INVENTORY_BLOCKED"
            ),
        "workflow_root":
            str(workflow_root),
        "files_expected":
            WORKFLOW_FILES,
        "files_missing":
            missing_files,
        "aggregate_reference_inventory":
            aggregate,
        "per_file_reference_inventory":
            file_results,
        "reclosure_needs":
            current_reclosure_needs,
        "workflow_mutation":
            False,
        "canonical_mutation":
            False,
        "next_gate":
            (
                "AFTER_V1364_VALIDATION_BUILD_ATOMIC_WORKFLOW_CURRENT_RECLOSURE_PATCH"
                if not missing_files
                else "RESTORE_MISSING_WORKFLOW_CURRENT_AUTHORITY_FILE"
            ),
    }

    out_dir = (repo / OUT_REL).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    result_path = (
        out_dir
        / "forecast_workflow_current_reference_integrity_preflight_v1365.json"
    )

    write_json(result_path, result)

    print(
        "--- Forecast workflow/current reference-integrity preflight v1.0.365 ---"
    )
    print(
        f"is_ready:                     {result['is_ready']}"
    )
    print(
        f"decision:                     {result['decision']}"
    )
    print(
        f"workflow files missing:       {len(missing_files)}"
    )

    print()
    print("--- aggregate reference inventory ---")

    for rec in PATTERNS:
        item = aggregate[rec["id"]]
        print(
            f"{rec['id']}: "
            f"hits={item['total_hit_count']} "
            f"files={item['files']} "
            f"class={item['classification']}"
        )

    print()
    print("--- reclosure needs ---")

    for need in current_reclosure_needs:
        print(f"  {need}")

    print()
    print("workflow_mutation:            False")
    print("canonical_mutation:           False")
    print(
        f"next_gate:                    {result['next_gate']}"
    )
    print(
        f"evidence:                     {result_path}"
    )

    return 0 if not missing_files else 1


if __name__ == "__main__":
    raise SystemExit(main())
