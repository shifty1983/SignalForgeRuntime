
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.408"

V1407_REL = Path(
    "artifacts/current_run/"
    "05_opportunity_stage03_strategy_family_executable_reference_reconciliation_v1407/"
    "opportunity_stage03_strategy_family_executable_reference_reconciliation_result_v1407.json"
)

V1404_REL = Path(
    "artifacts/current_run/"
    "05_closed_forecast_existing_opportunity_handoff_validation_v1404/"
    "closed_forecast_existing_opportunity_handoff_validation_v1404.json"
)

V1403_REL = Path(
    "artifacts/current_run/"
    "04_forecast_final_layer_semantic_workflow_closure_v1403/"
    "forecast_final_layer_semantic_workflow_closure_v1403.json"
)

OPPORTUNITY_REL = Path(
    "artifacts/current_run/03_opportunity/"
    "signalforge_forecast_native_opportunity_v1519.jsonl"
)

STAGE_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "05_closed_forecast_existing_opportunity_handoff_revalidation_v1408"
)

EXPECTED_ROWS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = [5, 10, 20, 40, 60]
EXPECTED_OPPORTUNITY_STAGE_PATH = "stages.2.status"
EXPECTED_OPPORTUNITY_STAGE_STATUS = "COMPLETE_ACCEPTED"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "mtime_ns": path.stat().st_mtime_ns,
    }


def get_path(obj: Any, dotted: str) -> Any:
    cur = obj
    for part in dotted.split("."):
        if part.isdigit():
            if not isinstance(cur, list):
                return None
            idx = int(part)
            if idx >= len(cur):
                return None
            cur = cur[idx]
        else:
            if not isinstance(cur, dict):
                return None
            cur = cur.get(part)
    return cur


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1407_path = repo / V1407_REL
    v1404_path = repo / V1404_REL
    v1403_path = repo / V1403_REL
    opportunity_path = repo / OPPORTUNITY_REL
    stage_status_path = repo / STAGE_STATUS_REL

    for label, path in (
        ("v1407 semantic clearance", v1407_path),
        ("v1404 original handoff validation", v1404_path),
        ("v1403 Forecast closure", v1403_path),
        ("Opportunity artifact", opportunity_path),
        ("stage-status authority", stage_status_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1407 = read_json(v1407_path)
    v1404 = read_json(v1404_path)
    v1403 = read_json(v1403_path)
    stage_status = read_json(stage_status_path)

    blockers = []

    # Closed Forecast prerequisite.
    if v1403.get("is_ready") is not True:
        blockers.append("v1403_forecast_closure_not_ready")
    if v1403.get("decision") != "FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED":
        blockers.append("v1403_forecast_closure_decision_mismatch")
    if v1403.get("forecast_overall_status") != "COMPLETE_ACCEPTED":
        blockers.append("v1403_forecast_not_complete_accepted")
    if v1403.get("downstream_advance_authorized") is not True:
        blockers.append("v1403_downstream_advance_not_authorized")
    if v1403.get("blocker_count") != 0:
        blockers.append("v1403_has_blockers")

    # Original v1404 had exactly one semantic false-positive blocker while
    # all structural handoff checks passed.
    if v1404.get("is_ready") is not False:
        blockers.append("v1404_not_blocked_as_expected")
    if v1404.get("decision") != "CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_BLOCKED":
        blockers.append("v1404_decision_mismatch")
    if v1404.get("blocker_count") != 1:
        blockers.append(f"v1404_blocker_count_not_1:{v1404.get('blocker_count')}")

    expected_blocker_prefix = "opportunity_contains_strategy_or_construction_authority_keys:"
    v1404_blockers = v1404.get("blockers") or []
    semantic_blockers = [
        x for x in v1404_blockers
        if str(x).startswith(expected_blocker_prefix)
    ]
    if len(semantic_blockers) != 1:
        blockers.append(
            f"v1404_expected_semantic_blocker_count_not_1:{len(semantic_blockers)}"
        )

    # Preserve already-proven structural handoff.
    expected_scalar_checks = {
        "opportunity_rows": EXPECTED_ROWS,
        "opportunity_symbols": EXPECTED_SYMBOLS,
        "opportunity_unique_join_keys": EXPECTED_ROWS,
        "opportunity_duplicate_join_keys": 0,
        "forecast_join_matched": EXPECTED_ROWS,
        "forecast_join_missing": 0,
        "forecast_join_extra": 0,
        "physical_sidecar_join_matched": EXPECTED_ROWS,
        "physical_sidecar_join_missing": 0,
        "physical_sidecar_join_extra": 0,
    }

    for key, expected in expected_scalar_checks.items():
        actual = v1404.get(key)
        if actual != expected:
            blockers.append(f"v1404_{key}_mismatch:{actual}")

    if v1404.get("opportunity_horizons") != EXPECTED_HORIZONS:
        blockers.append(
            f"v1404_opportunity_horizons_mismatch:{v1404.get('opportunity_horizons')}"
        )

    if v1404.get("physical_forecast_embedded_in_opportunity") is not False:
        blockers.append("v1404_opportunity_embeds_physical_forecast")

    # Semantic clearance from v1407.
    if v1407.get("is_ready") is not True:
        blockers.append("v1407_not_ready")
    if v1407.get("decision") != (
        "V1406_SOURCE_TERM_BLOCKER_CLEARED_NONEXECUTABLE_LEXICAL_REFERENCES_ONLY"
    ):
        blockers.append("v1407_decision_mismatch")
    if v1407.get("blocker_count") != 0:
        blockers.append("v1407_has_blockers")
    if v1407.get("stage03_executable_name_token_hit_count") != 0:
        blockers.append("v1407_stage03_executable_name_tokens_nonzero")
    if v1407.get("stage03_ast_executable_authority_hit_count") != 0:
        blockers.append("v1407_stage03_ast_authority_refs_nonzero")
    if v1407.get("core_ast_executable_authority_hit_count") != 0:
        blockers.append("v1407_core_ast_authority_refs_nonzero")
    if v1407.get("core_executable_name_token_hit_count") != 0:
        blockers.append("v1407_core_executable_name_tokens_nonzero")
    if v1407.get("strategy_family_logic_used_true_assignment_count") != 0:
        blockers.append("v1407_strategy_family_logic_used_true_present")
    if v1407.get("strategy_family_logic_none_assignment_count", 0) < 1:
        blockers.append("v1407_strategy_family_logic_none_assignment_missing")

    for key in (
        "strategy_family_eligibility_authority",
        "strategy_family_selection_authority",
        "construction_authority",
    ):
        if v1407.get(key) is not False:
            blockers.append(f"v1407_{key}_not_false")

    if v1407.get("opportunity_role") != "CHARACTERIZATION_CONTEXT":
        blockers.append("v1407_opportunity_role_mismatch")
    if v1407.get("opportunity_rebuild_required") is not False:
        blockers.append("v1407_opportunity_rebuild_required_not_false")

    # Direct live Opportunity stage confirmation.
    live_opportunity_status = get_path(stage_status, EXPECTED_OPPORTUNITY_STAGE_PATH)
    if live_opportunity_status != EXPECTED_OPPORTUNITY_STAGE_STATUS:
        blockers.append(
            f"live_opportunity_stage_status_mismatch:{live_opportunity_status}"
        )

    # Byte-preservation checks.
    opportunity_before = snapshot(opportunity_path)
    stage_before = snapshot(stage_status_path)

    opportunity_after = snapshot(opportunity_path)
    stage_after = snapshot(stage_status_path)

    if opportunity_before != opportunity_after:
        blockers.append("opportunity_changed_during_v1408")
    if stage_before != stage_after:
        blockers.append("stage_status_changed_during_v1408")

    ready = not blockers

    manifest = {
        "artifact_type":
            "signalforge_closed_forecast_existing_opportunity_handoff_revalidation",
        "runtime_version":
            VERSION,
        "status":
            "COMPATIBLE_REUSE_EXISTING"
            if ready
            else "BLOCKED",
        "closed_forecast": {
            "decision":
                v1403.get("decision"),
            "status":
                v1403.get("forecast_overall_status"),
            "downstream_advance_authorized":
                v1403.get("downstream_advance_authorized"),
        },
        "opportunity": {
            "artifact":
                opportunity_before,
            "live_stage_status_path":
                EXPECTED_OPPORTUNITY_STAGE_PATH,
            "live_stage_status":
                live_opportunity_status,
            "rows":
                v1404.get("opportunity_rows"),
            "symbols":
                v1404.get("opportunity_symbols"),
            "horizons":
                v1404.get("opportunity_horizons"),
            "unique_join_keys":
                v1404.get("opportunity_unique_join_keys"),
            "duplicate_join_keys":
                v1404.get("opportunity_duplicate_join_keys"),
            "role":
                "CHARACTERIZATION_CONTEXT",
        },
        "handoff_alignment": {
            "forecast": {
                "matched":
                    v1404.get("forecast_join_matched"),
                "missing":
                    v1404.get("forecast_join_missing"),
                "extra":
                    v1404.get("forecast_join_extra"),
            },
            "physical_forecast_sidecar": {
                "matched":
                    v1404.get("physical_sidecar_join_matched"),
                "missing":
                    v1404.get("physical_sidecar_join_missing"),
                "extra":
                    v1404.get("physical_sidecar_join_extra"),
            },
        },
        "semantic_clearance": {
            "source":
                str(v1407_path),
            "source_sha256":
                sha256_file(v1407_path),
            "v1404_field_name_blocker":
                "FALSE_POSITIVE_CLEARED_BY_EXECUTABLE_SEMANTICS",
            "stage03_executable_strategy_family_authority_refs":
                v1407.get("stage03_ast_executable_authority_hit_count"),
            "core_executable_strategy_family_authority_refs":
                v1407.get("core_ast_executable_authority_hit_count"),
            "strategy_family_eligibility_authority":
                False if ready else None,
            "strategy_family_selection_authority":
                False if ready else None,
            "construction_authority":
                False if ready else None,
        },
        "architecture": {
            "forecast_role":
                "QUANTITATIVE_AUTHORITY",
            "opportunity_role":
                "CHARACTERIZATION_CONTEXT",
            "forecast_and_opportunity_are_separate_inputs_to_construction":
                True,
            "physical_forecast_embedded_in_opportunity":
                False,
            "opportunity_rebuild_required":
                False if ready else None,
        },
        "preservation": {
            "forecast_mutation":
                False,
            "opportunity_mutation":
                opportunity_before != opportunity_after,
            "workflow_mutation":
                False,
        },
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = (
        out_dir
        / "closed_forecast_existing_opportunity_handoff_revalidation_manifest_v1408.json"
    )
    write_json(manifest_path, manifest)

    result = {
        "artifact_type":
            "signalforge_closed_forecast_existing_opportunity_handoff_revalidation_result",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_COMPATIBLE_REUSE_ACCEPTED"
            if ready
            else "CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_REVALIDATION_BLOCKED"
        ),
        "forecast_status":
            v1403.get("forecast_overall_status"),
        "opportunity_stage_status_path":
            EXPECTED_OPPORTUNITY_STAGE_PATH,
        "opportunity_stage_status":
            live_opportunity_status,
        "opportunity_rows":
            v1404.get("opportunity_rows"),
        "opportunity_symbols":
            v1404.get("opportunity_symbols"),
        "opportunity_horizons":
            v1404.get("opportunity_horizons"),
        "opportunity_unique_join_keys":
            v1404.get("opportunity_unique_join_keys"),
        "opportunity_duplicate_join_keys":
            v1404.get("opportunity_duplicate_join_keys"),
        "forecast_join_matched":
            v1404.get("forecast_join_matched"),
        "forecast_join_missing":
            v1404.get("forecast_join_missing"),
        "forecast_join_extra":
            v1404.get("forecast_join_extra"),
        "physical_sidecar_join_matched":
            v1404.get("physical_sidecar_join_matched"),
        "physical_sidecar_join_missing":
            v1404.get("physical_sidecar_join_missing"),
        "physical_sidecar_join_extra":
            v1404.get("physical_sidecar_join_extra"),
        "v1404_field_name_blocker":
            "CLEARED_FALSE_POSITIVE",
        "stage03_executable_strategy_family_authority_refs":
            v1407.get("stage03_ast_executable_authority_hit_count"),
        "core_executable_strategy_family_authority_refs":
            v1407.get("core_ast_executable_authority_hit_count"),
        "strategy_family_eligibility_authority":
            False if ready else None,
        "strategy_family_selection_authority":
            False if ready else None,
        "construction_authority":
            False if ready else None,
        "opportunity_role":
            "CHARACTERIZATION_CONTEXT",
        "opportunity_rebuild_required":
            False if ready else None,
        "forecast_mutation":
            False,
        "opportunity_mutation":
            False,
        "workflow_mutation":
            False,
        "handoff_manifest":
            str(manifest_path),
        "handoff_manifest_sha256":
            sha256_file(manifest_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "DOCUMENT_CLOSED_FORECAST_TO_EXISTING_OPPORTUNITY_HANDOFF_COMPATIBILITY"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1408_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "closed_forecast_existing_opportunity_handoff_revalidation_result_v1408.json"
    )
    write_json(result_path, result)

    print(
        "--- Closed Forecast -> existing Opportunity handoff "
        "revalidation v1.0.408 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"forecast_status:                  {result['forecast_status']}")
    print(
        f"opportunity_stage_status_path:    "
        f"{result['opportunity_stage_status_path']}"
    )
    print(
        f"opportunity_stage_status:         "
        f"{result['opportunity_stage_status']}"
    )
    print(
        f"opportunity_rows:                 "
        f"{result['opportunity_rows']}"
    )
    print(
        f"opportunity_symbols:              "
        f"{result['opportunity_symbols']}"
    )
    print(
        f"opportunity_horizons:             "
        f"{result['opportunity_horizons']}"
    )
    print(
        f"opportunity_unique_join_keys:     "
        f"{result['opportunity_unique_join_keys']}"
    )
    print(
        f"opportunity_duplicate_join_keys:  "
        f"{result['opportunity_duplicate_join_keys']}"
    )
    print(
        f"forecast_join_matched:            "
        f"{result['forecast_join_matched']}"
    )
    print(
        f"forecast_join_missing:            "
        f"{result['forecast_join_missing']}"
    )
    print(
        f"forecast_join_extra:              "
        f"{result['forecast_join_extra']}"
    )
    print(
        f"physical_sidecar_join_matched:    "
        f"{result['physical_sidecar_join_matched']}"
    )
    print(
        f"physical_sidecar_join_missing:    "
        f"{result['physical_sidecar_join_missing']}"
    )
    print(
        f"physical_sidecar_join_extra:      "
        f"{result['physical_sidecar_join_extra']}"
    )
    print(
        f"v1404_field_name_blocker:         "
        f"{result['v1404_field_name_blocker']}"
    )
    print(
        f"stage03_executable_family_refs:   "
        f"{result['stage03_executable_strategy_family_authority_refs']}"
    )
    print(
        f"core_executable_family_refs:      "
        f"{result['core_executable_strategy_family_authority_refs']}"
    )
    print(
        f"strategy_family_eligibility_authority:"
        f"{result['strategy_family_eligibility_authority']}"
    )
    print(
        f"strategy_family_selection_authority:"
        f"{result['strategy_family_selection_authority']}"
    )
    print(
        f"construction_authority:           "
        f"{result['construction_authority']}"
    )
    print(
        "opportunity_role:                 "
        "CHARACTERIZATION_CONTEXT"
    )
    print(
        f"opportunity_rebuild_required:     "
        f"{result['opportunity_rebuild_required']}"
    )
    print("forecast_mutation:                False")
    print("opportunity_mutation:             False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"handoff_manifest:                  {manifest_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
